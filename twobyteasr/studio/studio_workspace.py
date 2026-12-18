"""Construction collaborator for the Subtitle Studio workspace.

The builder is a plain Python object. Widgets and Qt resources remain owned by
SubtitleStudioPage and are created in their legacy order.
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QMenu,
    QAbstractItemView,
    QAbstractSpinBox,
    QButtonGroup,
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStackedLayout,
    QTabWidget,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..design.studio_theme import GREEN, StudioComboBox, apply_secondary_surface_theme, create_studio_menu
from ..providers.llm_config import (
    AI_SERVICE_SPECS,
    active_service_values,
    get_active_service,
    normalize_base_url,
    service_model_catalog,
)
from ..cover.cover_label import CoverPreviewLabel
from ..design.themed_icons import install_themed_tabs, install_themed_icon, themed_icon
from ..design.tool_menu import MenuPushButton, set_click_menu
from .studio_widgets import ScrubDoubleSpinBox
from ..design.components import StatusBadge

from ..i18n import bind_text

from ..i18n import tr
from ..design.typography import weighted_font

# Candidate row of the review strip: one ReviewCandidateCard (min 86 px).
# 2026-11-16 (user): the candy cards are compact (sentence on top, chips
# under it), so the row is their height and no blank band is left below.
REVIEW_DOCK_ROW_HEIGHT = 74


class CountChip(QPushButton):
    """A filter segment whose count is a small pill (2026-11-12, user,
    design A). ``text()`` stays "全部 250" for the code that reads it; only
    the painting splits it into the caption and the count."""

    def __init__(self, caption: str, key: str, parent=None):
        super().__init__(caption, parent)
        self.key = key

    def parts(self) -> tuple[str, str]:
        head, _, tail = self.text().rpartition(" ")
        if head and (tail.isdigit() or tail == "--"):
            return head, tail
        return self.text(), ""

    def pill_colors(self, theme, count: str) -> tuple[str, str]:
        from ..design.ui_theme import blend_hex
        busy = count.isdigit() and int(count) > 0
        if self.key == "all":
            return theme.text, theme.surface
        if self.key == "priority" and busy:
            return theme.warning, theme.text_on_accent
        if self.key == "critical" and busy:
            return theme.danger, theme.text_on_accent
        return blend_hex(theme.surface, theme.text, 0.14), theme.text_secondary

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        head, count = self.parts()
        metrics = self.fontMetrics()
        width = metrics.horizontalAdvance(head) + (metrics.horizontalAdvance(count) + 22 if count else 0) + 20
        return QSize(width, hint.height())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, super().minimumSizeHint().height())

    def paintEvent(self, event) -> None:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter
        from PySide6.QtWidgets import QStyle, QStyleOptionButton, QStylePainter
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        painter = QStylePainter(self)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        theme = theme_definition(theme_key())
        head, count = self.parts()
        metrics = self.fontMetrics()
        pill_text = count
        pill_font = self.font()
        pill_font.setPixelSize(max(10, self.font().pixelSize() - 2) if self.font().pixelSize() > 0 else 11)
        weighted_font(pill_font, 700)
        from PySide6.QtGui import QFontMetrics
        pill_metrics = QFontMetrics(pill_font)
        pill_width = pill_metrics.horizontalAdvance(pill_text) + 12 if pill_text else 0
        pill_height = pill_metrics.height() + 2
        room = self.width() - 12
        available = max(0, room - pill_width - (6 if pill_text else 0))
        if metrics.horizontalAdvance(head) > available:
            # A narrow list: the short word reads better than 「建…」.
            from ..i18n import tr as _tr
            head = _tr({"priority": "建议", "critical": "检查"}.get(self.key, head)) if self.key in {"priority", "critical"} else head
        head_width = min(metrics.horizontalAdvance(head), available)
        total = head_width + (6 + pill_width if pill_text else 0)
        left = (self.width() - total) / 2
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(self.palette().color(self.foregroundRole()) if not self.isChecked() else QColor(theme.text))
        painter.setFont(self.font())
        painter.drawText(QRectF(left, 0, head_width, self.height()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                         metrics.elidedText(head, Qt.TextElideMode.ElideRight, int(head_width)))
        if pill_text:
            fill, ink = self.pill_colors(theme, count)
            pill = QRectF(left + head_width + 6, (self.height() - pill_height) / 2, pill_width, pill_height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            painter.drawRoundedRect(pill, pill_height / 2, pill_height / 2)
            painter.setFont(pill_font)
            painter.setPen(QColor(ink))
            painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), pill_text)


class ResponsiveCueTableView(QTableView):
    first_selected_rows_painted = Signal(int)
    enter_edit_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._selection_paint_token = 0
        self._last_double_click_pos = None
        # Two-line reading view by default (2026-10-09, M16); the classic
        # five-column table stays available.
        self.reading = False
        # 2026-11-18 (user: Subtitle Studio must scroll as smoothly as the rest): pixel scrolling
        # lets the app-wide smooth wheel (design.smooth_scroll) glide this list; per-item
        # scrolling could only jump whole rows. scrollTo / centring on the playhead work the same.
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().valueChanged.connect(self._note_scroll)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_StaticContents, True)   # see resizeEvent

    def _note_scroll(self, _value):
        # Smooth scrolling keeps moving after the last wheel event.
        from time import perf_counter
        from ..playback.playback_gc_budget import note_gui_interaction
        self._last_scroll_at = perf_counter()
        note_gui_interaction()

    def mouseDoubleClickEvent(self, event) -> None:
        self._last_double_click_pos = event.position()
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() == Qt.KeyboardModifier.NoModifier
                and self.currentIndex().isValid()):
            self.enter_edit_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def expect_selected_rows_paint(self, token: int) -> None:
        self._selection_paint_token = int(token)
        self.viewport().update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._selection_paint_token and self.selectionModel().hasSelection():
            token = self._selection_paint_token
            self._selection_paint_token = 0
            self.first_selected_rows_painted.emit(token)

    def apply_responsive_layout(self) -> None:
        if self.model() is None or self.model().columnCount() < 5:
            return
        if self.reading:
            for column in (0, 1, 2, 4):
                self.setColumnHidden(column, True)
            self.setColumnHidden(3, False)
            return
        for column in (0, 1, 2, 3):
            self.setColumnHidden(column, False)
        compact = self.viewport().width() < 370
        self.setColumnHidden(4, compact)
        widths = (32, 88, 52) if compact else (36, 88, 66)
        widths = tuple(max(width, self.fontMetrics().horizontalAdvance(str(self.model().headerData(column, Qt.Orientation.Horizontal))) + 14) for column, width in enumerate(widths))
        for column, width in enumerate(widths):
            self.setColumnWidth(column, width)
        if not compact:
            self.setColumnWidth(4, 58)

    def resizeEvent(self, event) -> None:
        # 2026-12-08: dragging the divider under the list repainted every card on each step
        # (3-4 ms) though only the strip at the bottom changed. The rows are top-aligned and
        # do not depend on the height, so a height change paints just what comes into view;
        # a new width re-flows every card and repaints them all.
        super().resizeEvent(event)
        self.apply_responsive_layout()
        if event.oldSize().width() != event.size().width():
            self.viewport().update()


class StudioWorkspaceBuilder:
    """Build the workspace while retaining all widget fields on the page."""

    def __init__(
        self,
        page,
        *,
        advanced_live_canvas_type,
        cue_badge_delegate_type,
        cue_index_delegate_type,
        cue_table_model_type,
        mpv_canvas_type,
        position_overlay_type,
        waveform_timeline_type,
        subtitle_editor_type,
        icon,
        icon_label,
        time_spinbox,
    ):
        self.page = page
        self._advanced_live_canvas_type = advanced_live_canvas_type
        self._cue_badge_delegate_type = cue_badge_delegate_type
        self._cue_index_delegate_type = cue_index_delegate_type
        self._cue_table_model_type = cue_table_model_type
        self._mpv_canvas_type = mpv_canvas_type
        self._position_overlay_type = position_overlay_type
        self._waveform_timeline_type = waveform_timeline_type
        self._subtitle_editor_type = subtitle_editor_type
        self._icon = icon
        self._icon_label = icon_label
        self._time_spinbox = time_spinbox

    def build(self) -> None:
        for _stage in self.build_steps():
            pass

    def build_steps(self):
        """Create Qt controls on the GUI thread in dependency-ordered sections."""
        from ..design.gui_slices import GuiSlice, GUI_YIELD
        _gui_slice = GuiSlice()
        page = self.page
        from .effects_library_ui import bind_render_routes
        bind_render_routes(page)
        _icon = self._icon
        _icon_label = self._icon_label
        yield from _gui_slice.checkpoint()
        _time_spinbox = self._time_spinbox
        AdvancedLiveCanvas = self._advanced_live_canvas_type
        MpvCanvas = self._mpv_canvas_type
        SubtitlePositionOverlay = self._position_overlay_type
        yield from _gui_slice.checkpoint()
        WaveformTimeline = self._waveform_timeline_type
        _SubtitleEditCardEditor = self._subtitle_editor_type
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        yield from _gui_slice.checkpoint()
        outer.setSpacing(0)
        toolbar = QFrame()
        toolbar.setObjectName("studioToolbar")
        page.studio_toolbar = toolbar
        yield from _gui_slice.checkpoint()
        toolbar.installEventFilter(page)
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(12, 7, 12, 7)
        bar.setSpacing(6)
        yield from _gui_slice.checkpoint()
        page._studio_command_layout = bar
        back = page._tool_button("fa5s.arrow-left", "返回上一层", page._request_back)
        page.studio_back_button = back
        bar.addWidget(back)
        yield from _gui_slice.checkpoint()
        from ..design.elided_label import ElidedLabel
        page.filename = ElidedLabel("兔白字幕", minimum=120)
        page.filename.setObjectName("studioFilename")
        page.filename.setMinimumWidth(120)
        yield from _gui_slice.checkpoint()
        page.filename.setMaximumWidth(420)
        bar.addWidget(page.filename)
        page.filename.installEventFilter(page)
        from .studio_widgets import StudioStatusLabel
        yield from _gui_slice.checkpoint()
        page.save_state = StudioStatusLabel("未打开项目")
        page.save_state.setObjectName("studioSaveState")
        page.save_state.setMinimumWidth(110)
        page.save_state.setMaximumWidth(220)
        yield from _gui_slice.checkpoint()
        page.save_state.setWordWrap(False)
        # 2026-10-18 (user: 已自动保存 drawn under the home icon): an Ignored
        # policy hints 0 px, so a tight bar gave the label no room while its
        # 110 px minimum still sized it, on top of the next buttons. Preferred
        # keeps it between 110 and 220 px; long messages elide.
        page.save_state.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        bar.addWidget(page.save_state)
        page.save_state.installEventFilter(page)
        yield from _gui_slice.checkpoint()
        page.subtitle_tasks_button = page._tool_button("fa5s.tasks", "查看字幕任务进度与结果", page.show_subtitle_tasks)
        page.subtitle_tasks_button.setText("任务进度")
        # 2026-11-10 (user): a quiet round icon while idle; a progress pill
        # while AI work runs; a dot when finished results wait to be seen
        # (_refresh_subtitle_task_entry).
        page.subtitle_tasks_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        page.subtitle_tasks_button.setObjectName("studioSubtitleTasks")
        yield from _gui_slice.checkpoint()
        page.subtitle_tasks_button.setProperty("taskState", "idle")
        page.subtitle_tasks_button.setIconSize(QSize(15, 15))
        page.subtitle_tasks_button.setFixedWidth(32)
        page.subtitle_tasks_button.setCursor(Qt.CursorShape.PointingHandCursor)
        yield from _gui_slice.checkpoint()
        install_themed_icon(page.subtitle_tasks_button, "fa5s.tasks", "accent")
        page.subtitle_tasks_dot = QFrame(page.subtitle_tasks_button)
        page.subtitle_tasks_dot.setObjectName("studioTaskDot")
        page.subtitle_tasks_dot.setFixedSize(8, 8)
        yield from _gui_slice.checkpoint()
        page.subtitle_tasks_dot.move(22, 1)
        page.subtitle_tasks_dot.hide()
        bar.addWidget(page.subtitle_tasks_button)
        bar.addStretch(1)
        yield from _gui_slice.checkpoint()
        # 2026-10-23 (user's design B): the commands sit in tonal tracks by
        # kind (navigation / view / tools / export) instead of between
        # dividers. A track hides itself while all of its commands are hidden.
        from ..design.soft_widgets import SoftTrack
        nav_track, view_track, tool_track, export_track = SoftTrack(), SoftTrack(), SoftTrack(), SoftTrack()
        page._studio_toolbar_tracks = (nav_track, view_track, tool_track, export_track)
        bar.addWidget(nav_track)
        yield from _gui_slice.checkpoint()
        home = page._tool_button("fa5s.home", "返回字幕识别", page._request_return_home)
        page.studio_home_button = home
        nav_track.add(home)
        library = page._tool_button("fa5s.th-large", "兔白字幕工程库", page._request_return_library)
        yield from _gui_slice.checkpoint()
        library.setCheckable(True)
        page.studio_library_button = library
        nav_track.add(library)
        open_button = page._tool_button("fa5s.folder-open", "打开已有工程", page.open_project_dialog)
        yield from _gui_slice.checkpoint()
        page.studio_open_button = open_button
        nav_track.add(open_button)
        import_media = page._tool_button("fa5s.plus", "导入媒体", page.import_media_dialog)
        page.studio_import_media_button = import_media
        yield from _gui_slice.checkpoint()
        nav_track.add(import_media)
        def open_link_download():
            from ..app.link_download_controller import show_link_download
            show_link_download(page)
        page.studio_link_download_button = page._tool_button("fa5s.download", "链接下载", open_link_download)
        nav_track.add(page.studio_link_download_button)
        yield from _gui_slice.checkpoint()
        # 2026-10-26 (user's design B): running link downloads show here; the
        # controller attaches it the first time it is used.
        from ..app.link_quick_card import ProgressCapsule
        page.studio_link_capsule = ProgressCapsule()
        nav_track.add(page.studio_link_capsule)
        page.studio_hub_settings_button = page._tool_button(
            "fa5s.cog", "应用设置", page._show_hub_preferences
        )
        yield from _gui_slice.checkpoint()
        nav_track.add(page.studio_hub_settings_button)
        page.relink_button = page._tool_button("fa5s.link", "重新定位源媒体", page._relink_media)
        page.relink_button.hide()
        nav_track.add(page.relink_button)
        yield from _gui_slice.checkpoint()
        for button in nav_track.members:
            button.setIconSize(QSize(18, 18))
        # 2026-10-21 (user): 保存 / 撤销 / 重做 live in the Tool Panel header
        # (one row, built with the panel below), not on the bar. The keys
        # (Ctrl+S / Ctrl+Z / Ctrl+Y) go through the shortcut registry as before.
        page.save_button = page._tool_button("fa5s.save", "保存项目 ({key})", page.save, shortcut="save")
        page.studio_save_button = page.save_button
        undo_button = page._tool_button("fa5s.undo", "撤销 ({key})", page._undo_interactive, shortcut="undo")
        yield from _gui_slice.checkpoint()
        redo_button = page._tool_button("fa5s.redo", "重做 ({key})", page._redo_interactive, shortcut="redo")
        page.studio_undo_button, page.studio_redo_button = undo_button, redo_button
        undo_button.setEnabled(page.undo_stack.canUndo())
        redo_button.setEnabled(page.undo_stack.canRedo())
        yield from _gui_slice.checkpoint()
        page.undo_stack.canUndoChanged.connect(undo_button.setEnabled)
        page.undo_stack.canRedoChanged.connect(redo_button.setEnabled)
        page.workspace_actions: dict[str, QAction] = {}
        page.editor_field_actions: dict[str, QAction] = {}
        yield from _gui_slice.checkpoint()
        # Display mode lives in the Tool Panel settings menu, not the removed
        # workspace dropdown.
        page.mono_display_action = QAction("单语", page)
        page.bilingual_display_action = QAction("双语", page)
        for action in (page.mono_display_action, page.bilingual_display_action):
            action.setCheckable(True)
        page.mono_display_action.setChecked(True)
        yield from _gui_slice.checkpoint()
        page.mono_display_action.triggered.connect(lambda: page._set_bilingual_mode(False))
        page.bilingual_display_action.triggered.connect(lambda: page._set_bilingual_mode(True))
        page.cue_list_toggle_button = QPushButton("字幕列表")
        page.cue_list_toggle_button.setObjectName("studioButton")
        yield from _gui_slice.checkpoint()
        page.cue_list_toggle_button.setIcon(_icon("fa5s.list", GREEN))
        page.cue_list_toggle_button.setCheckable(True)
        page.cue_list_toggle_button.setChecked(True)
        bind_text(page.cue_list_toggle_button, '显示或收起字幕列表', property='toolTip')
        yield from _gui_slice.checkpoint()
        page.cue_list_toggle_button.pressed.connect(page.cue_list_toggle_button.repaint)
        page.cue_list_toggle_button.clicked.connect(      # the user's toggle slides (2026-11-18)
            lambda checked: page._set_major_panel_visible("cue_list", checked, animate=True)
        )
        bar.addWidget(view_track)
        view_track.add(page.cue_list_toggle_button)
        page.context_expand_button = QPushButton("工具面板")
        yield from _gui_slice.checkpoint()
        page.context_expand_button.setObjectName("studioButton")
        page.context_expand_button.setIcon(_icon("fa5s.columns", GREEN))
        page.context_expand_button.setCheckable(True)
        page.context_expand_button.setChecked(True)
        yield from _gui_slice.checkpoint()
        bind_text(page.context_expand_button, '显示或收起工具面板', property='toolTip')
        page.context_expand_button.pressed.connect(page.context_expand_button.repaint)
        page.context_expand_button.clicked.connect(page._toggle_context_panel)
        view_track.add(page.context_expand_button)
        # 2026-12-16 (user): panels can be moved, closed and kept as workspaces (panel_layout).
        page.workspace_menu_button = page._tool_button('fa5s.window-restore', '工作区：显示哪些面板、保存和恢复布局', None)
        bind_text(page.workspace_menu_button, '工作区')
        page.workspace_menu_button.setIconSize(QSize(16, 16))
        page.workspace_menu_button.setProperty('hideMenuIndicator', True)
        workspace_menu = create_studio_menu(page.workspace_menu_button, theme_on_show=True)

        def fill_workspaces():
            from .panel_layout_ui import fill_workspace_menu
            fill_workspace_menu(page.panel_layout, workspace_menu)
        set_click_menu(page.workspace_menu_button, workspace_menu, fill_workspaces)
        view_track.add(page.workspace_menu_button)
        page.object_mask_button = QPushButton('对象蒙版与追踪')
        page.object_mask_button.setObjectName('studioButton')
        page.object_mask_button.setCheckable(True)
        page.object_mask_button.setToolTip('直接绘制、智能选取和追踪画面中的对象')
        view_track.add(page.object_mask_button)
        page.review_mode_button = QPushButton("进入审核模式")
        yield from _gui_slice.checkpoint()
        page.review_mode_button.setObjectName("studioButton")
        # 2026-09-06（用户四图反馈·图三）：审核模式此前是工具行里唯一无图标的
        # 按钮；与行内其它工具按钮统一走 themed role 图标（随主题重着色）。
        install_themed_icon(page.review_mode_button, "fa5s.glasses", "primary")
        page.review_mode_button.setCheckable(True)
        page._shortcut_tooltip(page.review_mode_button, '{key} 进入 / 退出审核模式', 'toggle_review')
        yield from _gui_slice.checkpoint()
        page.review_mode_button.toggled.connect(page._set_review_mode)
        page.review_mode_button.setParent(page)
        page.review_mode_button.hide()
        find_replace = QPushButton("批量替换")
        yield from _gui_slice.checkpoint()
        page.studio_find_replace_button = find_replace
        find_replace.setObjectName("studioButton")
        find_replace.setStyleSheet("min-width: 86px; padding: 0 4px;")
        find_replace.setIcon(_icon("fa5s.exchange-alt", GREEN))
        yield from _gui_slice.checkpoint()
        page._shortcut_tooltip(find_replace, '查找并替换字幕文字 ({find} / {replace})',
                               {'find': 'find', 'replace': 'find_replace'})
        find_replace.pressed.connect(find_replace.repaint)
        find_replace.clicked.connect(page._open_find_replace)
        bar.addWidget(tool_track)
        tool_track.add(find_replace)
        yield from _gui_slice.checkpoint()
        # 2026-10-14: the user's own line-broken script, timed by the project's
        # word timestamps only (no model, no AI); see studio_script_match.
        script_match = QPushButton("匹配文稿")
        page.studio_script_match_button = script_match
        script_match.setObjectName("studioButton")
        bind_text(script_match, '贴上已断好句的完整文稿，只用字级时间对齐（不调用模型或 AI）', property='toolTip')
        yield from _gui_slice.checkpoint()

        def open_script_match():
            from .studio_script_match import open_script_match_dialog
            open_script_match_dialog(page)
        script_match.pressed.connect(script_match.repaint)
        script_match.clicked.connect(open_script_match)
        tool_track.add(script_match)
        # 2026-09-02（用户指示）：说话人管理改为与其它工具一致的
        # 文本按钮 + 同色图标，不再是无文字的白色纯图标。
        page.speaker_manager_button = QPushButton("说话人管理")
        yield from _gui_slice.checkpoint()
        page.speaker_manager_button.setObjectName("studioButton")
        page.speaker_manager_button.setIcon(_icon("fa5s.users", GREEN))
        bind_text(page.speaker_manager_button, '打开 Speaker Manager', property='toolTip')
        page.speaker_manager_button.pressed.connect(page.speaker_manager_button.repaint)
        page.speaker_manager_button.clicked.connect(page._open_speaker_manager)
        yield from _gui_slice.checkpoint()
        tool_track.add(page.speaker_manager_button)
        page.bilingual_toggle_button = MenuPushButton("双语 / 翻译")
        page.bilingual_toggle_button.setObjectName("studioButton")
        page.bilingual_toggle_button.setIcon(_icon("fa5s.language", GREEN))
        yield from _gui_slice.checkpoint()
        page.bilingual_toggle_button.setCheckable(True)
        bind_text(page.bilingual_toggle_button, '翻译选取字幕或整个工程；切换原文、译文、双语与排版', property='toolTip')
        from PySide6.QtWidgets import QMenu

        bilingual_menu = create_studio_menu(page, theme_on_show=True)
        yield from _gui_slice.checkpoint()
        # Original / translation / bilingual display, order, fonts, translation.
        from .studio_bilingual import build_menu as build_bilingual_menu
        build_bilingual_menu(page, bilingual_menu)
        page.bilingual_toggle_button.setMenu(bilingual_menu)
        tool_track.add(page.bilingual_toggle_button)
        yield from _gui_slice.checkpoint()
        page.studio_usage_button = QPushButton(tr('API 用量与费用'))
        page.studio_usage_button.setObjectName('studioButton')
        from .usage_dialog import open_usage
        page.studio_usage_button.clicked.connect(lambda: open_usage(page, project=page.project))
        yield from _gui_slice.checkpoint()
        # 2026-10-21 (user): only in ⋯, not on the bar; same window as before.
        page.studio_usage_button.setParent(page)
        page.studio_usage_button.hide()
        # 2026-12-05 (user): 画布背景 left the 视频 page for 「•••」→ 设置 (a small window of its own).
        page.canvas_background_button = QPushButton(tr('画布背景…'))
        page.canvas_background_button.setObjectName('studioButton')
        bind_text(page.canvas_background_button, '画面没铺满画布时，空出来的地方显示什么', property='toolTip')
        from .canvas_background_ui import open_canvas_background
        page.canvas_background_button.clicked.connect(lambda: open_canvas_background(page))
        page.canvas_background_button.setParent(page)
        page.canvas_background_button.hide()
        # 2026-12-09: 章节进度条 — its window from here too (its card is first on the 视频 page);
        # 2026-12-10 the window is the 章节向导 (Alt+C).
        page.chapter_bar_button = QPushButton(tr('章节向导…'))
        page.chapter_bar_button.setObjectName('studioButton')
        bind_text(page.chapter_bar_button, '分章、外观、位置三步做画面上的章节进度条，预览和成片一样', property='toolTip')
        def open_wizard():
            from .chapter_wizard import open_chapter_wizard
            open_chapter_wizard(page)
        page.chapter_bar_button.clicked.connect(open_wizard)
        page.chapter_bar_button.setParent(page)
        page.chapter_bar_button.hide()
        # 2026-10-13: punctuation style (添加标点 / 不加标点 / 保留原文) for preview
        # and every export; the manuscript is never rewritten by the choice.
        page.punctuation_button = MenuPushButton("标点")
        page.punctuation_button.setObjectName("studioButton")
        yield from _gui_slice.checkpoint()
        page.punctuation_button.setIcon(_icon("fa5s.paragraph", GREEN))
        punctuation_menu = create_studio_menu(page, theme_on_show=True)
        from .studio_punctuation import build_menu as build_punctuation_menu
        build_punctuation_menu(page, punctuation_menu)
        yield from _gui_slice.checkpoint()
        page.punctuation_button.setMenu(punctuation_menu)
        tool_track.add(page.punctuation_button)
        # 字幕简繁转换 (2026-10-19) is a submenu of 双语 / 翻译 since 2026-10-22
        # (user request); it has no toolbar button of its own.
        clip_assistant = QPushButton("剪辑助手")
        page.studio_clip_assistant_button = clip_assistant
        yield from _gui_slice.checkpoint()
        clip_assistant.setObjectName("studioButton")
        clip_assistant.setIcon(_icon("fa5s.film", GREEN))
        bind_text(clip_assistant, '录播爆点候选 / 剪辑助手', property='toolTip')
        clip_assistant.clicked.connect(page._open_clip_assistant)
        yield from _gui_slice.checkpoint()
        clip_assistant.setParent(page)
        clip_assistant.hide()
        shortcut_entry = QPushButton("快捷键设置")
        page.studio_shortcut_entry_button = shortcut_entry
        yield from _gui_slice.checkpoint()
        # One owned entry only. The old unattached icon button was later shown
        # by _set_hub_toolbar_mode(False), becoming an orphan native window.
        page.studio_shortcut_button = shortcut_entry
        shortcut_entry.setObjectName("studioButton")
        shortcut_entry.setStyleSheet("min-width: 86px; padding: 0 4px;")
        shortcut_entry.setIcon(_icon("fa5s.keyboard", GREEN))
        yield from _gui_slice.checkpoint()
        bind_text(shortcut_entry, '配置 Studio 快捷键', property='toolTip')
        shortcut_entry.clicked.connect(page._show_shortcut_settings)
        tool_track.add(shortcut_entry)
        # Keys come from the shortcut registry (_install_shortcuts re-keys them).
        find_replace_shortcut = QShortcut(QKeySequence(page._shortcut_values.get("find_replace", "Ctrl+H")), page)
        yield from _gui_slice.checkpoint()
        find_replace_shortcut.activated.connect(page._open_find_replace)
        page._find_replace_shortcut = find_replace_shortcut
        # Ctrl+F is the usual "find"; it opens the same find/replace tools.
        find_shortcut = QShortcut(QKeySequence(page._shortcut_values.get("find", "Ctrl+F")), page)
        find_shortcut.setAutoRepeat(False)
        find_shortcut.activated.connect(page._open_find_replace)
        yield from _gui_slice.checkpoint()
        page._find_shortcut = find_shortcut
        export = QPushButton("导出字幕")
        page.studio_export_button = export
        export.setObjectName("studioButton")
        yield from _gui_slice.checkpoint()
        export.setIcon(_icon("fa5s.file-export"))
        export.clicked.connect(page.export_subtitles)
        bar.addWidget(export_track)
        export_track.add(export)
        yield from _gui_slice.checkpoint()
        render = QPushButton("导出音视频")
        page.studio_render_button = render
        render.setObjectName("studioButton")
        from .color_grading_ui import bind_color_routes
        bind_color_routes(page)
        render.clicked.connect(page._open_render_dialog)
        yield from _gui_slice.checkpoint()
        export_track.add(render)
        # 2026-10-21 (user, later; ported 2026-10-24): the flag alone was not
        # recognisable, so the button says 回报问题 again, in the warning colour.
        # It sits right of 双语 in the tool track, and 压制成片 is always the last
        # command on the bar (the ••• menu ends the middle commands).
        page.report_problem_button = QPushButton()
        page.report_problem_button.setObjectName("studioReportProblemButton")
        bind_text(page.report_problem_button, '回报问题')
        yield from _gui_slice.checkpoint()
        bind_text(page.report_problem_button, '标记出问题的时间，导出诊断包给开发者', property='toolTip')
        bind_text(page.report_problem_button, '回报问题', property='accessibleName')
        from ..diagnostics.support_dialog import open_support_dialog
        page.report_problem_button.clicked.connect(lambda: open_support_dialog(page, page))
        yield from _gui_slice.checkpoint()
        tool_track.insert_after(page.bilingual_toggle_button, page.report_problem_button)
        # Less frequent commands share one menu; their existing buttons retain
        # signal/shortcut ownership and are used by the menu actions.
        # 2026-11-10 (user): 打开已有工程 (folder button on the left) and
        # 进入审核模式 (「▶ 开始审核」in the subtitle list) left this menu.
        page._studio_toolbar_overflow_widgets = (clip_assistant, page.canvas_background_button, page.chapter_bar_button,
                                                 page.studio_usage_button)
        # Menu groups, in this order; anything not listed goes under 视图.
        page._studio_overflow_groups = (
            ('工具', (find_replace, script_match, page.speaker_manager_button, clip_assistant,
                      page.report_problem_button)),
            ('设置', (page.punctuation_button, shortcut_entry, page.canvas_background_button, page.chapter_bar_button,
                      page.studio_usage_button)),
        )
        page._studio_compact_commands = (page.speaker_manager_button, shortcut_entry, find_replace, script_match)
        yield from _gui_slice.checkpoint()
        # Leave the bar first to last when it is too narrow (_fit_studio_toolbar).
        page._studio_toolbar_collapse_order = (script_match, shortcut_entry, find_replace,
                                               page.punctuation_button,
                                               page.speaker_manager_button, page.report_problem_button,
                                               page.workspace_menu_button, page.cue_list_toggle_button,
                                               page.context_expand_button)
        # Collapsible like the rest, but still shown in the project-free Hub header,
        # and back on the bar whenever the commands that had to go left room for it.
        page._studio_hub_commands = (page.report_problem_button,)
        page._studio_toolbar_return_commands = (page.report_problem_button,)
        overflow = page._tool_button('fa5s.ellipsis-h', '更多工作区操作', None)
        page.workspace_more_button = overflow
        yield from _gui_slice.checkpoint()
        overflow_menu=create_studio_menu(overflow, theme_on_show=True)
        from .studio_prerender import WorkArea
        page._render_work_area = WorkArea(page)
        def update_workspace_menu():
            overflow_menu.clear()
            sources = page._studio_toolbar_overflow_widgets
            sources += tuple(getattr(page, '_studio_toolbar_collapsed', ()))
            from ..design.rich_menu import add_header
            grouped = []
            listed = set()
            for title, members in page._studio_overflow_groups:
                chosen = [source for source in members if source in sources]
                listed.update(chosen)
                grouped.append((title, chosen))
            grouped.append(('视图', [source for source in sources if source not in listed]))
            ordered = []
            for title, chosen in grouped:
                if chosen:
                    ordered.append(title)
                    ordered.extend(chosen)
            for source in ordered:
                if isinstance(source, str):
                    if overflow_menu.actions():
                        overflow_menu.addSeparator()
                    add_header(overflow_menu, tr(source))
                    continue
                if source.menu() is not None:
                    submenu = source.menu()
                    submenu.setTitle(source.text())
                    submenu.setIcon(source.icon())
                    overflow_menu.addMenu(submenu)
                    continue
                action=overflow_menu.addAction(source.icon(), source.text() or source.toolTip())
                action.setEnabled(source.isEnabled())
                action.setCheckable(source.isCheckable())
                action.setChecked(source.isChecked())
                action.triggered.connect(lambda _checked=False, button=source: button.click())
            from .quick_command_palette import add_tools_menu
            add_tools_menu(page, overflow_menu)
            overflow_menu.addAction(page._render_work_area.action)
            # 2026-12-03 (user, design ③): 插件 left the tool-panel header.
            from .plugin_manager_ui import open_plugins
            overflow_menu.addSeparator()
            overflow_menu.addAction(themed_icon('fa5s.puzzle-piece', 'secondary'), tr('插件中心…'),
                                    lambda: open_plugins(page))
        set_click_menu(overflow, overflow_menu, update_workspace_menu)
        yield from _gui_slice.checkpoint()
        overflow.setProperty('hideMenuIndicator', True)  # "•••" already says "more"
        # Ends the middle commands, so 压制成片 stays rightmost (2026-10-21, user).
        bar.insertWidget(bar.indexOf(export_track), overflow)
        # 2026-12-09 (user): background exports stay in view while the next project is edited.
        from ..exports.background_exports_ui import BackgroundExportButton
        page.background_export_button = BackgroundExportButton(
            toolbar, studio=True,
            refit=lambda: page._sync_navigation_chrome() if hasattr(page, "_studio_compact_commands") else None)
        bar.insertWidget(bar.indexOf(export_track), page.background_export_button)
        from ..design.presentation import button_role
        yield from _gui_slice.checkpoint()
        for button, role, icon_name in (
            (page.cue_list_toggle_button,'toggle','fa5s.list'),
            (page.context_expand_button,'toggle','fa5s.columns'),
            (page.speaker_manager_button,'ghost','fa5s.users'),
            (page.bilingual_toggle_button,'secondary','fa5s.language'),
            (page.studio_usage_button,'secondary','fa5s.chart-bar'),
            (page.canvas_background_button,'secondary','fa5s.fill-drip'),
            (page.chapter_bar_button,'secondary','fa5s.stream'),
            (page.review_mode_button,'secondary','fa5s.glasses'),
            (find_replace,'secondary','fa5s.exchange-alt'),
            (script_match,'secondary','fa5s.align-left'),
            (clip_assistant,'secondary','fa5s.film'),
            (shortcut_entry,'secondary','fa5s.keyboard'),
            (page.punctuation_button,'secondary','fa5s.paragraph'),
            (export,'secondary','fa5s.file-export'),(render,'secondary','fa5s.file-video'),
            (page.report_problem_button,'secondary','fa5s.flag')):
            button_role(button,role,icon=icon_name)
        # 2026-10-14 (user screenshot): 「标点」 kept the old outlined combo look
        # with a green icon. 2026-10-23 (design B): 「压制成片」 is the one filled
        # accent command, at the end of the export track.
        for button in (page.punctuation_button, page.bilingual_toggle_button):
            button.setProperty('hasMenu', True)
        render.setProperty('emphasis', 'accent')
        install_themed_icon(render, 'fa5s.file-video', 'on_accent')
        yield from _gui_slice.checkpoint()
        page.report_problem_button.setProperty('emphasis', 'warning')
        install_themed_icon(page.report_problem_button, 'fa5s.flag', 'warning')
        # The application header is intentionally removed in Studio focus
        # mode. Keep the expected desktop controls in the Studio toolbar.
        controls = QFrame()
        controls.setObjectName("studioWindowControls")
        yield from _gui_slice.checkpoint()
        controls_layout = QHBoxLayout(controls)
        controls_layout.setContentsMargins(4, 0, 0, 0)
        controls_layout.setSpacing(1)
        page.studio_minimize_button = page._window_control(
            "fa5s.minus", "最小化", lambda: page.window().showMinimized()
        )
        yield from _gui_slice.checkpoint()
        page.studio_maximize_button = page._window_control(
            "fa5s.square", "最大化", page._toggle_window_maximized
        )
        page.studio_close_button = page._window_control(
            "fa5s.times", "关闭", lambda: page.window().close(), close=True
        )
        for control in (page.studio_minimize_button, page.studio_maximize_button, page.studio_close_button):
            controls_layout.addWidget(control)
        bar.addWidget(controls)
        yield from _gui_slice.checkpoint()
        outer.addWidget(toolbar)
        page._hub_toolbar_hidden = [
            page.studio_save_button if hasattr(page, "studio_save_button") else page.save_button,
            undo_button, redo_button, page.cue_list_toggle_button, page.context_expand_button,
            page.workspace_menu_button, page.object_mask_button,
            page.speaker_manager_button, find_replace, shortcut_entry, export, render,
            import_media,
            # A per-project display choice; nothing to set in the library (2026-10-14).
            page.punctuation_button, script_match,
        ]
        page._hub_toolbar_hidden.extend([page.relink_button])
        page._hub_toolbar_hidden.extend(toolbar.findChildren(QFrame, "toolbarDivider"))
        yield from _gui_slice.checkpoint()
        page._set_hub_toolbar_mode(True)
        yield '工作台工具栏'
        page.teach_banner = QFrame()
        page.teach_banner.setObjectName("studioTeachBanner")
        yield from _gui_slice.checkpoint()
        page._apply_teach_banner_theme()
        teach_layout = QHBoxLayout(page.teach_banner)
        teach_layout.setContentsMargins(14, 6, 10, 6)
        teach_layout.setSpacing(8)
        yield from _gui_slice.checkpoint()
        page.teach_text = QLabel()
        page.teach_text.setWordWrap(True)
        teach_layout.addWidget(page.teach_text, 1)
        page.teach_close = page._tool_button("fa5s.times", "关闭提示", page.teach_banner.hide)
        yield from _gui_slice.checkpoint()
        teach_layout.addWidget(page.teach_close)
        page.teach_banner.hide()
        outer.addWidget(page.teach_banner)

        from .studio_media_availability import StudioMediaAvailability
        yield from _gui_slice.checkpoint()
        page.media_availability = StudioMediaAvailability(page, outer)
        page.audio_status_banner = QFrame(page)
        audio_row = QHBoxLayout(page.audio_status_banner)
        page.audio_status_label = QLabel('')
        yield from _gui_slice.checkpoint()
        page.audio_status_label.setWordWrap(True)
        audio_row.addWidget(page.audio_status_label, 1)
        page.audio_retry_button = QPushButton('重试音频')
        page.audio_retry_button.clicked.connect(page._retry_audio_output)
        yield from _gui_slice.checkpoint()
        audio_row.addWidget(page.audio_retry_button)
        page.audio_silent_button = QPushButton('无声预览')
        page.audio_silent_button.clicked.connect(page._select_silent_preview)
        audio_row.addWidget(page.audio_silent_button)
        yield from _gui_slice.checkpoint()
        outer.addWidget(page.audio_status_banner)
        page.audio_status_banner.hide()

        page.workspace_host = QWidget(page)
        page.workspace_splitter = QSplitter(Qt.Orientation.Vertical, page.workspace_host)
        yield from _gui_slice.checkpoint()
        page.workspace_splitter.setObjectName("studioWorkspaceSplitter")
        page.workspace_splitter.setChildrenCollapsible(False)
        page.workspace_splitter.setHandleWidth(5)
        # 2026-10-22 (user): live, like the side dividers. The 2026-08
        # rubber band showed only a line and moved the video after release,
        # which users saw as the picture following "one beat late". mpv's
        # window and picture now match the surface within 1 ms of each step
        # (scripts/verify_studio_splitter_headed.py).
        page.workspace_splitter.setOpaqueResize(True)
        yield from _gui_slice.checkpoint()
        page.upper_splitter = QSplitter(Qt.Orientation.Horizontal, page.workspace_splitter)
        page.upper_splitter.setObjectName("studioUpperSplitter")
        page.upper_splitter.setChildrenCollapsible(False)
        page.upper_splitter.setHandleWidth(5)
        yield from _gui_slice.checkpoint()
        page.upper_splitter.setOpaqueResize(True)

        page.cue_list_panel = yield from self._cue_list_panel_steps()
        page.upper_splitter.addWidget(page.cue_list_panel)

        yield '字幕列表'
        page.center_splitter = QSplitter(Qt.Orientation.Vertical, page.upper_splitter)
        page.center_splitter.setObjectName("studioCenterSplitter")
        page.center_splitter.setChildrenCollapsible(False)
        page.center_splitter.setHandleWidth(5)
        yield from _gui_slice.checkpoint()
        page.center_splitter.setOpaqueResize(True)
        video_host = QWidget(page.center_splitter)
        # 2026-10-22: no fixed minimum below the picture + review strip;
        # 160 px squeezed the strip's legend onto the candidate cards.
        video_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        video_layout = QVBoxLayout(video_host)
        yield from _gui_slice.checkpoint()
        video_layout.setContentsMargins(0, 0, 0, 0)
        video_layout.setSpacing(0)
        from . import project_canvas
        from .video_viewport import VideoViewportHost
        overlay_host = VideoViewportHost(video_host) if sys.platform == 'win32' else QWidget(video_host)
        yield from _gui_slice.checkpoint()
        overlay_host.setObjectName("studioVideoOverlayHost")
        page.video_overlay_host = overlay_host
        video_stack = QGridLayout(overlay_host)
        video_stack.setContentsMargins(0, 0, 0, 0)
        yield from _gui_slice.checkpoint()
        video_stack.setSpacing(0)
        page.video = MpvCanvas(overlay_host, studio_owner=page)
        page.video.error.connect(page._show_video_error)
        page.video.position_changed.connect(page._position_changed)
        yield from _gui_slice.checkpoint()
        page.video.playback_state_changed.connect(page._playback_state_changed)
        # 十八轮：双击视频层 → AI 字幕工坊（对话式二修特效字幕）。
        page.video.workshop_requested.connect(page._open_web_theme_workshop)
        if isinstance(overlay_host, VideoViewportHost):
            overlay_host.set_canvas(page.video)
        else:
            video_stack.addWidget(page.video, 0, 0)
        from .object_mask_ui import MaskCompositionScene
        yield from _gui_slice.checkpoint()
        from ..playback.audio_engine import StudioAudioEngine

        page.video_compositor = MaskCompositionScene(page.video)
        page.audio_engine = StudioAudioEngine(page)
        page.video.playback_prepare = lambda: page._sync_video_compositor(int(page.timeline.playhead_ms))
        yield from _gui_slice.checkpoint()
        page.video.playback_ready = page._playback_buffers_ready
        page.audio_engine.telemetry_changed.connect(page._audio_output_state_changed)
        page.video.audio_playback_failed.connect(page._audio_playback_failed)
        page.video.set_external_clock_provider(page.audio_engine.clock_observation)
        yield from _gui_slice.checkpoint()
        page.video_compositor.transform_preview.connect(page._video_transform_previewed)
        page.video_compositor.transform_committed.connect(page._video_transform_committed)
        from . import space_ui
        page.video_compositor.space_preview.connect(lambda *args: space_ui.preview_space(page, *args))
        page.video_compositor.space_committed.connect(lambda *args: space_ui.commit_space(page, *args))
        from .canvas_fit_menu import install as install_fit_menu
        install_fit_menu(page)  # 2026-12-05: 适应画布 / 铺满画布 on a right-click of the selected clip
        # 2026-12-05: corner drags on the canvas follow the 视频 page's 等比 link (built later; on until then).
        page.video_compositor.scale_linked = lambda: (
            getattr(page, "video_scale_link", None) is None or page.video_scale_link.isChecked())
        empty_host = QWidget(overlay_host)
        empty_host.setObjectName("studioVideoEmptyHost")
        yield from _gui_slice.checkpoint()
        empty_layout = QVBoxLayout(empty_host)
        empty_layout.setContentsMargins(20, 20, 20, 20)
        empty_layout.setSpacing(0)
        empty_layout.addStretch(1)
        yield from _gui_slice.checkpoint()
        page.video_drop_zone = QFrame()
        page.video_drop_zone.setObjectName("studioVideoDropZone")
        page.video_drop_zone.setMinimumSize(280, 220)
        page.video_drop_zone.setMaximumWidth(720)
        yield from _gui_slice.checkpoint()
        page.video_drop_zone.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        drop_layout = QVBoxLayout(page.video_drop_zone)
        drop_layout.setContentsMargins(28, 24, 28, 24)
        drop_layout.setSpacing(10)
        yield from _gui_slice.checkpoint()
        page.video_empty_icon = QLabel()
        page.video_empty_icon.setObjectName("studioVideoEmptyIcon")
        page.video_empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page.video_empty_icon.setPixmap(_icon("fa5s.film").pixmap(40, 40))
        yield from _gui_slice.checkpoint()
        drop_layout.addWidget(page.video_empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        page.video_empty_label = QLabel("拖入视频或音频")
        page.video_empty_label.setObjectName("studioVideoEmptyHint")
        page.video_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        yield from _gui_slice.checkpoint()
        page.video_empty_label.setWordWrap(True)
        page.video_empty_label.setMinimumWidth(0)
        drop_layout.addWidget(page.video_empty_label)
        page.video_empty_import = QPushButton("导入媒体")
        yield from _gui_slice.checkpoint()
        page.video_empty_import.setObjectName("studioPrimary")
        page.video_empty_import.setMinimumHeight(36)
        page.video_empty_import.setMinimumWidth(132)
        page.video_empty_import.setCursor(Qt.CursorShape.PointingHandCursor)
        yield from _gui_slice.checkpoint()
        page.video_empty_import.clicked.connect(page.import_media_dialog)
        drop_layout.addWidget(page.video_empty_import, 0, Qt.AlignmentFlag.AlignHCenter)
        recovery_row = QHBoxLayout()
        recovery_row.setSpacing(8)
        yield from _gui_slice.checkpoint()
        page.video_empty_retry = QPushButton("重试")
        page.video_empty_retry.setObjectName("studioPrimary")
        page.video_empty_retry.clicked.connect(page._retry_media_ingest)
        page.video_empty_retry.hide()
        yield from _gui_slice.checkpoint()
        recovery_row.addWidget(page.video_empty_retry)
        page.video_empty_reselect = QPushButton("重新选择")
        page.video_empty_reselect.setObjectName("studioButton")
        page.video_empty_reselect.clicked.connect(page.import_media_dialog)
        yield from _gui_slice.checkpoint()
        page.video_empty_reselect.hide()
        recovery_row.addWidget(page.video_empty_reselect)
        drop_layout.addLayout(recovery_row)
        page.video_empty_note = QLabel("支持 MP4 / FLV / MKV / MOV / MP3 / WAV 等常用格式")
        yield from _gui_slice.checkpoint()
        page.video_empty_note.setObjectName("studioVideoEmptyNote")
        page.video_empty_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page.video_empty_note.setWordWrap(True)
        page.video_empty_note.setMinimumWidth(0)
        yield from _gui_slice.checkpoint()
        drop_layout.addWidget(page.video_empty_note)
        empty_layout.addWidget(page.video_drop_zone, 0, Qt.AlignmentFlag.AlignCenter)
        empty_layout.addStretch(1)
        page.video_empty_hint = empty_host
        yield from _gui_slice.checkpoint()
        empty_host.hide()
        video_stack.addWidget(empty_host, 0, 0)
        # One child overlay stack owns every Studio visual. A Qt.Tool here is
        # an independent top-level HWND and can flash outside the main window.
        page.advanced_cue_overlay = AdvancedLiveCanvas(page.video)
        page.advanced_cue_overlay.hide()
        yield from _gui_slice.checkpoint()

        # A separate native owned tool stays above mpv without resizing it.
        from .caption_editor_panel import CaptionEditorPanel
        from .caption_editor_window import CaptionEditorWindow
        page.subtitle_edit_dock = CaptionEditorWindow(page)
        page.subtitle_edit_card = CaptionEditorPanel(_SubtitleEditCardEditor, page.subtitle_edit_dock)
        yield from _gui_slice.checkpoint()
        page.subtitle_edit_dock.set_panel(page.subtitle_edit_card)
        page.subtitle_edit_title = page.subtitle_edit_card.title
        page.subtitle_edit_input = page.subtitle_edit_card.editor
        page.caption_close_button = page.subtitle_edit_card.close_button
        yield from _gui_slice.checkpoint()
        page.caption_close_button.clicked.connect(lambda: page._cancel_bound_caption_editor(trigger='header_close'))
        page.subtitle_edit_input.commit_requested.connect(
            lambda advance=False: page._commit_canvas_inline_edit(advance=advance))
        page.subtitle_edit_input.cancel_requested.connect(page._cancel_canvas_inline_edit)
        page.subtitle_edit_input.composition_changed.connect(
            lambda active: setattr(page, '_studio_ime_composing', active))
        yield from _gui_slice.checkpoint()
        page.subtitle_edit_input.textChanged.connect(page._queue_edit_preview)
        page._apply_subtitle_edit_card_theme()
        # The sequence retains its native canvas, overlays and transport.
        # Sources own a separate decoder and never rebind that canvas.
        page.source_tabs = QTabWidget()
        page.source_tabs.setObjectName('studioSourceTabs')
        # 2026-11-18: QTabWidget paints no style-sheet background of its own,
        # so the tab row showed the window behind it (white under another
        # theme). The Studio sheet's #studioSourceTabs rule fills it.
        page.source_tabs.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        yield from _gui_slice.checkpoint()
        page.source_tabs.setMinimumWidth(275)
        page.source_tabs.addTab(page.cue_list_panel, '字幕列表')
        # 2026-12-03 (user approved 合并版 ③): the AI actions get their own left page —
        # scope first, then 文字 / 时间与识别 / 画面 (studio/ai_actions_page).
        from .ai_actions_page import AiActionsPage
        page.ai_actions_page = AiActionsPage(page, page.source_tabs)
        page.ai_actions_tab_index = page.source_tabs.addTab(page.ai_actions_page, 'AI')
        page.source_tabs.setTabToolTip(page.ai_actions_tab_index, '所有 AI 功能：先选范围，再选要做的事')
        yield from _gui_slice.checkpoint()
        from .studio_source_monitor import StudioSourceMonitor
        page.source_monitor = StudioSourceMonitor(page, parent=page, deferred_build=True)
        yield from _gui_slice.checkpoint()
        page.source_tabs.addTab(page.source_monitor, '源素材')
        from .mission_strip_ui import FinishChecklistPanel, MicroUpgradePill
        page.finish_checklist_panel = FinishChecklistPanel(page.source_tabs, deferred=True)
        page.finish_checklist_tab_index = page.source_tabs.addTab(page.finish_checklist_panel, '专名与方案')
        # Each transport keeps its own intent. The source's hideEvent pauses
        # that source; opening its tab never pauses or rebinds the sequence.
        page.upper_splitter.insertWidget(0, page.source_tabs)
        from . import space_views
        video_layout.addWidget(space_views.install(page, overlay_host, video_host), 1)      # the monitor and its 3D views
        page.video.install_object_masks(page, video_layout)
        page.micro_upgrade_pill = MicroUpgradePill(video_host)
        page.micro_upgrade_pill.hide()
        video_layout.addWidget(page.micro_upgrade_pill, 0)
        from .studio_finish_flow import install_studio_finish_wiring
        install_studio_finish_wiring(page)
        page.subtitle_edit_dock.hide()
        yield from _gui_slice.checkpoint()
        yield '视频承载区'
        page.review_summary_strip = QFrame()
        page.review_summary_strip.setObjectName("reviewSummaryStrip")
        strip_layout = QVBoxLayout(page.review_summary_strip)
        yield from _gui_slice.checkpoint()
        # 2026-11-16 (user picked design A 糖果条): same layout, rounded parts.
        # Status pill, one reason line, a progress capsule, pill buttons with
        # their key, a round collapse button; keys as keycaps in one row.
        strip_layout.setContentsMargins(14, 9, 14, 7)
        strip_layout.setSpacing(8)
        strip_header = QHBoxLayout()
        strip_header.setSpacing(8)
        # 2026-10-22: these texts elide (full text on hover); at their full
        # width the strip held the video column at 886 px, so the side
        # dividers could not move on a 1536 px wide (1080p 125%) window.
        from ..design.elided_label import ElidedLabel
        from .review_strip_widgets import ReviewKeyLegend, ReviewPillButton
        yield from _gui_slice.checkpoint()
        page.review_status_pill = QFrame()
        page.review_status_pill.setObjectName("reviewStatusPill")
        page.review_status_pill.setMaximumWidth(320)
        status_layout = QHBoxLayout(page.review_status_pill)
        status_layout.setContentsMargins(5, 4, 13, 4)
        status_layout.setSpacing(7)
        page.review_status_dot = QLabel()
        page.review_status_dot.setObjectName("reviewStatusDot")
        page.review_status_dot.setFixedSize(20, 20)
        page.review_status_dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        status_layout.addWidget(page.review_status_dot)
        page.review_summary_text = ElidedLabel("需要检查：-", mode=Qt.TextElideMode.ElideRight, minimum=80)
        page.review_summary_text.setObjectName("reviewIssueSummary")
        status_layout.addWidget(page.review_summary_text, 1)
        for part in (page.review_status_pill, page.review_status_dot, page.review_summary_text):
            part.setProperty("tone", "warn")
        strip_header.addWidget(page.review_status_pill, 0)
        page.review_reason_label = ElidedLabel("", mode=Qt.TextElideMode.ElideRight, minimum=40)
        yield from _gui_slice.checkpoint()
        page.review_reason_label.setObjectName("reviewReason")
        strip_header.addWidget(page.review_reason_label, 1)
        progress = QWidget()
        progress.setObjectName("reviewProgressBox")
        progress_layout = QVBoxLayout(progress)
        progress_layout.setContentsMargins(0, 0, 4, 0)
        progress_layout.setSpacing(3)
        page.review_queue_label = QLabel("需要检查  - / -")
        page.review_queue_label.setObjectName("reviewQueueCount")
        yield from _gui_slice.checkpoint()
        page.review_queue_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        progress_layout.addWidget(page.review_queue_label)
        page.review_progress = QProgressBar()
        page.review_progress.setObjectName("reviewProgress")
        page.review_progress.setTextVisible(False)
        page.review_progress.setFixedHeight(6)
        page.review_progress.setRange(0, 1)
        page.review_progress.setValue(0)
        progress_layout.addWidget(page.review_progress)
        strip_header.addWidget(progress, 0)
        review_confirm = ReviewPillButton("当前正确", "fa5s.check", key="Enter", primary=True)
        page.review_confirm_button = review_confirm
        yield from _gui_slice.checkpoint()
        page._shortcut_tooltip(review_confirm, '确认当前字幕，不修改文本 ({key})', 'confirm_review')
        review_confirm.clicked.connect(page._confirm_current_review)
        strip_header.addWidget(review_confirm)
        review_replay = ReviewPillButton("重听", "fa5s.volume-up")
        yield from _gui_slice.checkpoint()
        page._shortcut_tooltip(review_replay, '再听一遍这一条 ({key})', 'review_play_context')
        review_replay.clicked.connect(page._play_review_context)
        strip_header.addWidget(review_replay)
        review_details = ReviewPillButton("详情", "fa5s.info-circle")
        yield from _gui_slice.checkpoint()
        bind_text(review_details, '来源、覆盖和格式记录', property='toolTip')
        review_details.clicked.connect(page._show_current_issue_details)
        strip_header.addWidget(review_details)
        review_collapse = QToolButton()
        yield from _gui_slice.checkpoint()
        review_collapse.setObjectName("reviewCollapseButton")
        install_themed_icon(review_collapse, "fa5s.chevron-up", "secondary")
        review_collapse.setIconSize(QSize(12, 12))
        review_collapse.setFixedSize(32, 32)
        bind_text(review_collapse, '收起或展开审核面板', property='toolTip')
        review_collapse.setCheckable(True)
        yield from _gui_slice.checkpoint()
        review_collapse.toggled.connect(page._toggle_review_dock)
        strip_header.addWidget(review_collapse)
        strip_layout.addLayout(strip_header)
        page.review_dock_candidates = QWidget()
        yield from _gui_slice.checkpoint()
        page.review_dock_candidate_layout = QGridLayout(page.review_dock_candidates)
        page.review_dock_candidate_layout.setContentsMargins(0, 0, 0, 0)
        page.review_dock_candidate_layout.setHorizontalSpacing(8)
        page.review_dock_candidate_layout.setVerticalSpacing(6)
        yield from _gui_slice.checkpoint()
        # 2026-10-15: one fixed-height row. Rebuilt cards used to change the
        # strip between 125 and 255 px per caption, so the video above it
        # (mpv, captions, overlays) re-laid out on every review step.
        page.review_dock_scroll = QScrollArea()
        page.review_dock_scroll.setObjectName("reviewDockScroll")
        page.review_dock_scroll.setWidgetResizable(True)
        page.review_dock_scroll.setFrameShape(QFrame.Shape.NoFrame)
        yield from _gui_slice.checkpoint()
        page.review_dock_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page.review_dock_scroll.setFixedHeight(REVIEW_DOCK_ROW_HEIGHT)
        page.review_dock_scroll.setWidget(page.review_dock_candidates)
        strip_layout.addWidget(page.review_dock_scroll)
        yield from _gui_slice.checkpoint()
        page.review_legend = ReviewKeyLegend()
        strip_layout.addWidget(page.review_legend)
        page.review_summary_strip.hide()
        yield from _gui_slice.checkpoint()
        video_layout.addWidget(page.review_summary_strip)
        # Keep exactly one regular Qt child for Transform painting/interaction.
        # It must never become a helper top-level HWND.
        page.position_overlay = SubtitlePositionOverlay(page.video, top_level=False)
        # The canvas is the project's, not the size of the file the player holds (project_canvas).
        page.video.video_display_size_changed.connect(
            lambda width, height: project_canvas.player_size(page, width, height))
        yield from _gui_slice.checkpoint()
        page.position_overlay.position_moved.connect(page._position_overlay_moved)
        page.position_overlay.position_committed.connect(page._position_overlay_committed)
        page.position_overlay.font_size_preview.connect(page._position_overlay_font_preview)
        page.position_overlay.font_size_committed.connect(page._position_overlay_font_committed)
        yield from _gui_slice.checkpoint()
        page.position_overlay.position_cancelled.connect(page._position_overlay_cancelled)
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(page._carried_captions_moved)
        page.position_overlay.doubleClickRequested.connect(page._edit_caption_from_canvas)
        page.position_overlay.interaction_started.connect(
            page._position_overlay_interaction_started
        )
        # The page's application filter receives these events once. Installing
        # it on video too repeats every Move/Resize and renderer publication.
        page.position_slider = QSlider(Qt.Orientation.Horizontal)
        yield from _gui_slice.checkpoint()
        page.position_slider.setRange(0, 1000)
        page.position_slider.sliderMoved.connect(page._slider_seek)
        page.position_slider.hide()
        page.center_splitter.addWidget(video_host)
        yield from _gui_slice.checkpoint()

        page.cue_editor = QFrame()
        page.cue_editor.setObjectName("cueEditor")
        page.cue_editor.setMinimumHeight(88)
        editor_layout = QVBoxLayout(page.cue_editor)
        yield from _gui_slice.checkpoint()
        editor_layout.setContentsMargins(14, 7, 12, 8)
        editor_layout.setSpacing(5)

        page.editor_fields = QHBoxLayout()
        fields = page.editor_fields
        yield from _gui_slice.checkpoint()
        fields.setSpacing(5)
        page.editor_title = QLabel("当前字幕编辑器")
        page.editor_title.setObjectName("sectionTitle")
        fields.addWidget(page.editor_title)
        yield from _gui_slice.checkpoint()
        fields.addSpacing(5)
        page.speaker_label = QLabel("说话人")
        page.speaker_label.setObjectName("fieldLabel")
        fields.addWidget(page.speaker_label)
        yield from _gui_slice.checkpoint()
        page.speaker = StudioComboBox()
        page.speaker.setMinimumWidth(104)
        page.speaker.setMaximumWidth(150)
        page.speaker.setProperty("i18nUserText", True)
        yield from _gui_slice.checkpoint()
        page.speaker.currentIndexChanged.connect(page._speaker_changed)
        fields.addWidget(page.speaker)
        page.editor_field_widgets = {"speaker": (page.speaker_label, page.speaker)}
        page.start_label = QLabel("开始")
        yield from _gui_slice.checkpoint()
        page.start_label.setObjectName("fieldLabel")
        fields.addWidget(page.start_label)
        page.start_ms = _time_spinbox()
        page.start_ms.setMaximumWidth(138)
        yield from _gui_slice.checkpoint()
        page.start_ms.editingFinished.connect(page._timing_fields_changed)
        fields.addWidget(page.start_ms)
        page.editor_field_widgets["start"] = (page.start_label, page.start_ms)
        page.duration_label = QLabel("时长")
        yield from _gui_slice.checkpoint()
        page.duration_label.setObjectName("fieldLabel")
        fields.addWidget(page.duration_label)
        page.duration_ms = _time_spinbox()
        page.duration_ms.setMaximumWidth(138)
        yield from _gui_slice.checkpoint()
        page.duration_ms.editingFinished.connect(page._timing_fields_changed)
        fields.addWidget(page.duration_ms)
        page.editor_field_widgets["duration"] = (page.duration_label, page.duration_ms)
        page.end_ms = _time_spinbox()
        yield from _gui_slice.checkpoint()
        fields.addStretch(1)
        page.mono_button = QPushButton("单语")
        page.bilingual_button = QPushButton("双语")
        bind_text(page.mono_button, '单语显示模式', property='toolTip')
        yield from _gui_slice.checkpoint()
        bind_text(page.bilingual_button, '双语显示模式', property='toolTip')
        page.language_group = QButtonGroup(page)
        page.language_group.setExclusive(True)
        for button in (page.mono_button, page.bilingual_button):
            button.setObjectName("filterChip")
            button.setCheckable(True)
            page.language_group.addButton(button)
            # 2026-09-02：编辑字段旁的双语 chip 退役（工具栏语言按钮接管）；
            # 保留对象以兼容 _set_bilingual_mode 的既有引用。
            button.hide()
        yield from _gui_slice.checkpoint()
        page.mono_button.setChecked(True)
        page.mono_button.clicked.connect(lambda: page._set_bilingual_mode(False))
        page.bilingual_button.clicked.connect(lambda: page._set_bilingual_mode(True))
        page.editor_field_widgets["language"] = (page.mono_button, page.bilingual_button)
        yield from _gui_slice.checkpoint()
        page.editor_metadata = QWidget(page.cue_editor)
        page.editor_metadata.setLayout(fields)
        page.editor_metadata.hide()
        editor_layout.addWidget(page.editor_metadata)
        yield from _gui_slice.checkpoint()

        from .caption_text_tools import CaptionInputEdit as InputLatencyTextEdit
        page.cue_text = InputLatencyTextEdit(page.cue_editor)
        page.cue_text.setObjectName("cueText")
        bind_text(page.cue_text, '当前字幕文本', property='placeholderText')
        yield from _gui_slice.checkpoint()
        page.cue_text.setMinimumHeight(58)
        page.cue_text.textChanged.connect(page._text_changed)
        # 2026-10-22: Ctrl+Enter splits the current caption at the text cursor.
        page._cue_text_split_shortcut = QShortcut(QKeySequence("Ctrl+Return"), page.cue_text)
        page._cue_text_split_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        yield from _gui_slice.checkpoint()
        page._cue_text_split_shortcut.activated.connect(lambda: page.cue_controller.split_at_text(
            page.selected_cue_id, page.cue_text._caption_tools.split_position(),
            page.cue_text.mapToGlobal(page.cue_text.cursorRect().bottomLeft())))
        from .studio_translation_edit import TranslationTextEdit
        page.translation_text = TranslationTextEdit(page, page.cue_editor)
        page.translation_text.setObjectName("cueText")
        yield from _gui_slice.checkpoint()
        bind_text(page.translation_text, '第二语言文本', property='placeholderText')
        page.translation_text.setMinimumHeight(54)
        page.translation_text.hide()
        # Timeline/List inline editing are the primary paths. The text widgets
        # are reparented into the compact Style panel below, so the central
        # video no longer gives up height to a duplicate editor.
        page.cue_editor.hide()
        yield from _gui_slice.checkpoint()
        page.center_splitter.setStretchFactor(0, 1)
        page.center_splitter.setSizes([648])
        page.upper_splitter.addWidget(page.center_splitter)

        yield '字幕编辑区'
        page.context_panel = QFrame(page.upper_splitter)
        page.context_panel.setObjectName("contextPanel")
        # Includes the QTabWidget's private stack and lazy, nested tool pages.
        page.context_panel.setProperty("instantToolPages", True)
        page.context_panel.setMinimumWidth(360)
        # 2026-10-11: the splitter may widen the tool panel (clip candidates are
        # long texts); 520 left no room to drag it wider on large screens.
        page.context_panel.setMaximumWidth(760)
        yield from _gui_slice.checkpoint()
        page.context_panel.setMinimumHeight(120)
        context_layout = QVBoxLayout(page.context_panel)
        context_layout.setContentsMargins(0, 0, 0, 0)
        context_layout.setSpacing(0)
        yield from _gui_slice.checkpoint()
        context_header = QHBoxLayout()
        context_header.setContentsMargins(10, 5, 6, 0)
        context_title = QLabel("工具面板")
        context_title.setObjectName("sectionTitle")
        yield from _gui_slice.checkpoint()
        context_header.addWidget(context_title)
        context_header.addStretch(1)
        # 2026-12-03 (user, design ③): 效果与过渡 moved into the 动效 page,
        # 调色 became its own page and 插件 went to the top bar's 「•••」.
        # 2026-10-21 (user): 保存 / 撤销 / 重做 moved here from the top bar, one
        # row next to the panel title; same buttons, states and tooltips.
        for button in (page.save_button, page.studio_undo_button, page.studio_redo_button):
            context_header.addWidget(button)
        context_header.addSpacing(6)
        yield from _gui_slice.checkpoint()
        # 2026-09-06（用户四图反馈·图四）：面板头的「字幕显示」（文A 图标）按钮删除
        # ——与工具栏「双语」按钮重复；单语/双语切换与 AI 翻译入口都从工具栏走。
        # mono/bilingual_display_action 保留：菜单语义动作仍被 _set_bilingual_mode 使用。
        page.context_fold_button = page._tool_button("fa5s.chevron-right", "收起工具面板", page._collapse_context_panel)
        context_header.addWidget(page.context_fold_button)
        context_layout.addLayout(context_header)
        page.context_header = context_header  # the style tab adds its scope summary here
        from PySide6.QtWidgets import QStackedWidget
        yield from _gui_slice.checkpoint()
        page.context_stack = QStackedWidget(page.context_panel)
        page.context_drawer = QTabWidget(page.context_stack)
        page.context_drawer.setObjectName("contextDrawer")
        page.context_drawer.tabBar().hide()
        yield from _gui_slice.checkpoint()
        # Keep tab geometry inside a narrow context drawer. The page toggles
        # scroll buttons only when measured tab content exceeds the available
        # width, so wide layouts retain the clean non-scrolling baseline.
        # Expanding tabs share the full drawer width so the tool group sits
        # centered instead of piling up at the left edge.
        page.context_drawer.tabBar().setUsesScrollButtons(True)
        page.context_drawer.tabBar().setExpanding(True)
        page.context_drawer.tabBar().setElideMode(Qt.TextElideMode.ElideNone)
        page.context_drawer.setIconSize(QSize(18, 18))
        yield from _gui_slice.checkpoint()
        page._context_tab_mode = ""
        page.context_drawer.addTab(self._scroll_context_panel((yield from self._ai_panel_steps())), QIcon(), "AI设计")
        # 二十七轮（agy 复审）：样式面板内容随特效字幕模式伸缩，常驻细滚动条
        # 明示可滚——展开快速调整时不再像"布局截断"。
        yield 'AI 工具'
        style_panel = yield from page.style_controller._style_panel_steps()
        yield from _gui_slice.checkpoint()
        style_scroll = self._scroll_context_panel(style_panel)
        style_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        page.context_drawer.addTab(style_scroll, QIcon(), "样式")
        yield '字幕样式'
        from .tool_panel_pages import MotionPage
        page.motion_page = MotionPage(
            page, self._self_scrolling_context_panel(page.motion_panel, page.motion_inspector.cards_scroll))
        page.motion_tab_index = page.context_drawer.addTab(page.motion_page, QIcon(), "动效")
        yield '动效面板'
        # Attach the empty scroll area first. Reparenting a complete inspector
        # repolishes hundreds of controls in a single addTab().
        inspector = QWidget()
        inspector.setObjectName("videoInspector")
        QVBoxLayout(inspector)
        video_scroll = self._scroll_context_panel(inspector)
        page.video_transform_tab_index = page.context_drawer.addTab(video_scroll, QIcon(), "视频")
        yield from _gui_slice.checkpoint()
        yield from self._video_transform_panel_steps(inspector)
        self._register_context_wheels(inspector, video_scroll)
        yield '视频面板'
        from .studio_highlight_ui import HighlightAssistantPanel
        highlight = page._highlight_surface = HighlightAssistantPanel(deferred=True)
        highlight.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        highlight.setMinimumWidth(0)
        def prepare_highlight(panel):
            self._self_scrolling_context_panel(panel, panel.settings_area)
            from ..design.theme_scopes import prepare_steps
            from ..i18n import current_language
            for _ in prepare_steps(page,branch=panel,language=current_language()):
                pass
        highlight.controls_created = prepare_highlight
        page.highlight_tab_index = page.context_drawer.addTab(highlight, QIcon(), "剪辑助手")
        yield '剪辑助手面板'
        from .studio_media_pool_ui import StudioMediaPoolPanel

        page.media_pool_panel = StudioMediaPoolPanel(page)
        page.media_pool_tab_index = page.context_drawer.addTab(
            self._scroll_context_panel(page.media_pool_panel), QIcon(), "素材"
        )
        yield '素材面板'
        from .tool_panel_pages import append_pages
        append_pages(page, self._scroll_context_panel)
        for index, tip in enumerate(("AI设计", "样式", "动效", "视频", "剪辑助手", "素材", "蒙版", "调色", "本机素材库")):
            page.context_drawer.setTabToolTip(index, tip)
        install_themed_tabs(page.context_drawer, [
            ("fa5s.magic", "secondary"), ("fa5s.palette", "secondary"),
            ("fa5s.play-circle", "secondary"), ("fa5s.expand-arrows-alt", "secondary"), ("fa5s.cut", "secondary"),
            ("fa5s.photo-video", "secondary"), ("fa5s.mask", "secondary"), ("fa5s.adjust", "secondary"),
            ("fa5s.archive", "secondary"),
        ])
        page.context_drawer.currentChanged.connect(page._remember_context_tab)
        from .tool_tab_bar import ToolTabSelector
        yield from _gui_slice.checkpoint()
        page.context_tools = ToolTabSelector(page.context_drawer, page.context_panel, manage=True)
        from .tool_panel_pages import install_tab_management
        install_tab_management(page, page.context_tools)
        context_layout.addWidget(page.context_tools)
        page.context_stack.currentChanged.connect(lambda _index:page.context_tools.setVisible(page.context_stack.currentWidget() is page.context_drawer))
        page.context_stack.addWidget(page.context_drawer)
        page.context_stack.setCurrentWidget(page.context_drawer)
        yield from _gui_slice.checkpoint()
        context_layout.addWidget(page.context_stack, 1)
        page.upper_splitter.addWidget(page.context_panel)
        page.upper_splitter.setStretchFactor(0, 0)
        page.upper_splitter.setStretchFactor(1, 1)
        yield from _gui_slice.checkpoint()
        page.upper_splitter.setStretchFactor(2, 0)
        page.upper_splitter.setSizes([320, 680, 440])
        page.upper_splitter.splitterMoved.connect(
            lambda *_args: (
                page._update_editor_compactness(),
                page._update_cue_table_layout(),
            )
        )
        # QSplitter already resizes all children in the same geometry pass.
        # Keep the only lightweight adaptive label update on the horizontal
        # splitter; never force layouts or drain posted events while dragging.
        page.workspace_splitter.addWidget(page.upper_splitter)
        yield from _gui_slice.checkpoint()

        yield '工具面板'
        # 2026-12-16 (user): a side panel can also sit beside the tracks. The two hidden spares keep the tracks
        # at position 1, as the picture is above (panel_layout).
        page.lower_splitter = QSplitter(Qt.Orientation.Horizontal, page.workspace_splitter)
        page.lower_splitter.setObjectName("studioLowerSplitter")
        page.lower_splitter.setChildrenCollapsible(False)
        page.lower_splitter.setHandleWidth(5)
        page.lower_splitter.setOpaqueResize(True)
        timeline_host = page.timeline_host = QFrame(page.lower_splitter)
        for side in (0, 2):
            spare = QWidget()
            spare.hide()
            page.lower_splitter.insertWidget(side, spare)
        page.lower_splitter.setStretchFactor(1, 1)
        page.lower_splitter.splitterMoved.connect(lambda *_args: page._update_cue_table_layout())
        page.workspace_splitter.addWidget(page.lower_splitter)
        yield from _gui_slice.checkpoint()
        # 2026-12-08: views put off what only has to be right once a divider rests.
        from . import splitter_drag
        for splitter in (page.workspace_splitter, page.upper_splitter, page.center_splitter, page.lower_splitter):
            splitter_drag.watch(splitter)
        timeline_host.setObjectName("timelineHost")
        timeline_layout = QVBoxLayout(timeline_host)
        yield from _gui_slice.checkpoint()
        timeline_layout.setContentsMargins(0, 0, 0, 0)
        timeline_layout.setSpacing(0)
        timeline_toolbar = QHBoxLayout()
        # Parent controls as they are created; removing an unparented layout
        # item during construction can invalidate its native style resources.
        timeline_layout.addLayout(timeline_toolbar)
        yield from _gui_slice.checkpoint()
        from .project_range_ui import ProjectRangeBar
        page.project_range_bar = ProjectRangeBar(lambda:page.project,
            lambda:page.timeline.playhead_ms, lambda ms:page._seek(ms/1000.0),
            page.undo_stack, page)
        timeline_layout.addWidget(page.project_range_bar)
        # 2026-10-09 (M16, user): I and O already mark the range on the
        # ruler in green; the in/out row, clear-range, auto-avoid, save-frame
        # and cover controls leave this extra row. The range is named and
        # cleared from the timeline context menu, auto-avoid lives in the
        # timeline options menu, frame/cover become icon buttons.
        page.project_range_bar.hide()
        yield from _gui_slice.checkpoint()
        page.auto_stacking_toggle=QCheckBox('字幕自动避让')
        page.auto_stacking_toggle.setObjectName('timelineToggleChip')
        page.auto_stacking_toggle.setChecked(True)
        bind_text(page.auto_stacking_toggle, '每条字幕显示期间保持避让位置，结束后释放空位；新字幕按可见边缘紧凑排列。右键可预览基础位置重排。', property='toolTip')
        yield from _gui_slice.checkpoint()
        def toggle_stacking(checked):
            if page.project:
                page.project.studio_state['auto_subtitle_stacking']=bool(checked)
                page._changed()
        page.auto_stacking_toggle.toggled.connect(toggle_stacking)
        page.auto_stacking_toggle.setContextMenuPolicy(Qt.CustomContextMenu)
        def fill_stacking_menu(menu):
            from .display_handoff_ui import bridge_short_gaps
            from .subtitle_layout_ui import rearrange_now
            def scope_ids(scope):
                if not page.project:return []
                from ..timeline.studio_edit_sequence import source_cue_id_of
                current_id = source_cue_id_of(str(page.selected_cue_id or ''))
                current = next((c for c in page.project.cues if c.id == current_id), None)
                if scope == 'all':return [c.id for c in page.project.cues]
                if scope == 'speaker':return [c.id for c in page.project.cues if current and c.speaker_id == current.speaker_id]
                if scope == 'selected':
                    rows=page.cue_table.selectionModel().selectedRows()
                    return [str(page.cue_model.data(page.cue_model.index(row.row(),0),Qt.UserRole)) for row in rows]
                return [page.selected_cue_id] if page.selected_cue_id else []
            # 2026-10-18 (user): the four 预览… re-layouts and the other reviews
            # were used about never; 2026-11-10 (user) they left the menu
            # (open_layout_preview / open_handoff_preview stay for acceptance).
            # The everyday actions are one click, one undo step each.
            selected = menu.addAction('重新排版选中字幕的位置',
                                      lambda: rearrange_now(page, scope_ids('selected') or scope_ids('current')))
            selected.setToolTip(tr('没有多选时排当前这条；手动摆放或带关键帧的不动，可撤销'))
            every = menu.addAction('重新排版全部字幕的位置', lambda: rearrange_now(page, scope_ids('all')))
            every.setToolTip(tr('重叠的字幕自动上下错开；手动摆放或带关键帧的不动，可撤销'))
            bridge = menu.addAction('修复字幕闪轴 / 衔接短空隙', lambda: bridge_short_gaps(page))
            bridge.setToolTip(tr('上一条字幕的结束接到下一条的开始；下一条的开始时间不变，可撤销'))
            supplement = menu.addAction('导入已听审的补录字幕…', page._open_supplement_import_dialog)
            # 2026-12-09: retime the current track / review an external subtitle against it.
            from .subtitle_sync_ui import open_subtitle_sync
            from .subtitle_diff_ui import open_subtitle_diff
            retime = menu.addAction(tr('字幕时间同步…'), lambda: open_subtitle_sync(page))
            retime.setToolTip(tr('当前这条字幕所在的轨道：按语音自动对齐、整体平移、换算帧率或两点拉伸，可撤销'))
            compare = menu.addAction(tr('与外部字幕比较…'), lambda: open_subtitle_diff(page))
            compare.setToolTip(tr('逐条看外部 SRT / ASS 和当前轨道的文字、时间差异，选中的采用，一次撤销'))
            for action in (selected, every, bridge, supplement, retime, compare):
                action.setEnabled(page.project is not None)
            if getattr(page, '_nested_work_path', None) is not None:
                supplement.setEnabled(False)

        def stacking_menu(point):
            from PySide6.QtWidgets import QMenu
            menu = QMenu(page.auto_stacking_toggle)
            fill_stacking_menu(menu)
            menu.exec(page.auto_stacking_toggle.mapToGlobal(point))
        page.auto_stacking_toggle.customContextMenuRequested.connect(stacking_menu)
        def refresh_stacking():
            if not page.project:return
            from ..caption_style.subtitle_stacking import project_stack_layout
            control=page.auto_stacking_toggle
            control.blockSignals(True)
            control.setChecked(page.project.studio_state.get('auto_subtitle_stacking',True))
            control.blockSignals(False)
            warnings=project_stack_layout(page.project).warnings
            bind_text(control, '字幕自动避让 ⚠' if warnings else '字幕自动避让')
            bind_text(control, '\n'.join(warnings[:8]) if warnings else '每条字幕显示期间保持避让位置，结束后释放空位；保留人工基础位置。右键可按范围重新排版，一次撤销。', property='toolTip')
        page.project_range_bar._timer.timeout.connect(refresh_stacking)
        yield from _gui_slice.checkpoint()
        page.auto_stacking_toggle.setParent(page)
        page.auto_stacking_toggle.hide()
        page._fill_stacking_menu = fill_stacking_menu
        timeline_toolbar.setContentsMargins(12, 6, 10, 6)
        yield from _gui_slice.checkpoint()
        # 2026-11-12 (user): no 「时间轴」 title, so the 当前字幕 pill fits left
        # of the transport while it stays under the video.
        yield from _gui_slice.checkpoint()
        page.media_pool_button = page._tool_button(
            "fa5s.photo-video",
            "打开媒体池",
            lambda: page._toggle_drawer(page.media_pool_tab_index),
        )
        page.add_video_track_button = page._tool_button(
            "fa5s.layer-group", "新建视频轨", page._add_video_track
        )
        from ..timeline.studio_track_delete import add_subtitle_track
        page.add_subtitle_track_button = page._tool_button(
            'fa5s.closed-captioning', '新建字幕轨 · 按 {key} 在此轨添加字幕', lambda: add_subtitle_track(page),
            shortcut='add_subtitle')
        yield from _gui_slice.checkpoint()
        # 2026-10-21 (user): media pool, new tracks and transitions moved into
        # 「…」 and the "+" above the track names, so the bar fits one row. The
        # buttons stay (hidden) for their shortcut hints and existing callers.
        for button in (page.media_pool_button, page.add_video_track_button, page.add_subtitle_track_button):
            button.setParent(page)
            button.hide()
        # Just the T (its key): the tooltip says what it does.
        page.add_subtitle_button = page._tool_button(
            'fa6s.t', '添加字幕 ({key}) · 在播放头创建字幕块', page._add_subtitle_at_playhead, shortcut='add_subtitle')
        timeline_toolbar.addWidget(page.add_subtitle_button)
        page.selection_tool_button = page._tool_button("fa5s.mouse-pointer", "选择工具 ({key})", lambda: page._set_timeline_tool("selection"), shortcut="selection_tool")
        yield from _gui_slice.checkpoint()
        page.track_forward_tool_button = page._tool_button("fa5s.arrow-right", "轨道向前选择 ({key}) · Shift 单轨", lambda: page._set_timeline_tool("track_forward"), shortcut="track_forward_tool")
        page.razor_tool_button = page._tool_button("fa5s.cut", "剃刀工具 ({key})——移动鼠标预览切点与前后文字，点击切开；Esc 取消", lambda: page._set_timeline_tool("razor"), shortcut="razor_tool")
        # 2026-09-03（用户需求重做）：合并工具点选字幕后按住向左/右拖动即定向
        # 合并；再点击另一条字幕则两点配对。不再拿播放头处的旧选中当合并对象。
        page.merge_tool_button = page._tool_button("fa5s.link", "合并工具 ({key})——点选字幕后拖动方向合并", lambda: page._set_timeline_tool("merge"), shortcut="merge_tool")
        # 2026-12-06 (user): the object mask tool sits with the timeline tools. Chosen, a drag on the
        # picture selects at once; Alt switches AI 框选 / 矩形 / 椭圆 / 钢笔 (studio/object_mask_tool.py).
        page.object_mask_tool_button = page._tool_button(
            "fa5s.vector-square", "对象蒙版工具 ({key}) · 在画面上直接框选 · Alt 换形状",
            lambda: page._set_timeline_tool("object_mask"), shortcut="object_mask_tool")
        for button in (page.selection_tool_button, page.track_forward_tool_button, page.razor_tool_button, page.merge_tool_button,
                       page.object_mask_tool_button):
            button.setCheckable(True)
            timeline_toolbar.addWidget(button)
        yield from _gui_slice.checkpoint()
        page.selection_tool_button.setChecked(True)
        from .studio_transition_ui import menu as transition_menu
        transition_button=page._tool_button('fa5s.adjust','转场 · {video} 视频 / {audio} 音频',lambda:None,
                                            shortcut={'video':'video_transition','audio':'audio_transition'})
        yield from _gui_slice.checkpoint()
        set_click_menu(transition_button, transition_menu(page))
        transition_button.setParent(page)
        transition_button.hide()
        page.transition_button = transition_button
        yield from _gui_slice.checkpoint()
        page.clip_selection_count=QLabel('')
        timeline_toolbar.addWidget(page.clip_selection_count)
        timeline_toolbar.addWidget(page._toolbar_divider())
        cue_commands = (
            page._tool_button("fa5s.cut", "拆分当前字幕 ({key})", page._split_current, shortcut="split"),
            page._tool_button("fa5s.link", "与下一条合并 ({key})", page._merge_next, shortcut="merge"),
            page._tool_button("fa5s.step-backward", "波纹向前合并 ({key})", lambda: page.cue_controller.merge_with_neighbor(-1), shortcut="merge_previous"),
            page._tool_button("fa5s.step-forward", "波纹向后合并 ({key})", lambda: page.cue_controller.merge_with_neighbor(1), shortcut="merge_next"),
            page._tool_button("fa5s.trash-alt", "删除当前字幕 ({key})", page._delete_current, shortcut="delete"),
        )
        yield from _gui_slice.checkpoint()
        for button in cue_commands:
            timeline_toolbar.addWidget(button)
        timeline_toolbar.addWidget(page._toolbar_divider())
        page.smart_align_button = page._tool_button("fa5s.magic", "智能修轴当前字幕", page._smart_align_current)
        timeline_toolbar.addWidget(page.smart_align_button)
        yield from _gui_slice.checkpoint()
        page.loop_cue_button = page._tool_button("fa5s.sync-alt", "循环当前字幕（前后留 250/300ms）",
                                                page._toggle_loop_current, "loop_cue")
        page.loop_cue_button.setCheckable(True)
        timeline_toolbar.addWidget(page.loop_cue_button)
        timeline_toolbar.addWidget(page._toolbar_divider())
        page.ai_optimize_button = page._tool_button("fa5s.magic", "AI 优化当前字幕", lambda: page._toggle_drawer(0))
        yield from _gui_slice.checkpoint()
        page.reasr_button = page._tool_button("fa5s.microphone", "重新识别当前字幕", page._reasr_current)
        page.cue_more_button = page._tool_button("fa5s.ellipsis-h", "更多操作 · 编辑当前字幕、排版、媒体池与转场", None)
        for button in (page.ai_optimize_button, page.reasr_button, page.cue_more_button):
            timeline_toolbar.addWidget(button)
        timeline_toolbar.addWidget(page._toolbar_divider())
        yield from _gui_slice.checkpoint()
        transport_start = page._tool_button("fa5s.step-backward", "上一帧 ({key})", lambda: page._frame_step(True), shortcut="frame_left")
        timeline_toolbar.addWidget(transport_start)
        page.play_button = page._tool_button("fa5s.play", "播放或暂停 ({key})", page._toggle_playback, shortcut="play_pause")
        page.play_button.setProperty("transportRole", "play")
        yield from _gui_slice.checkpoint()
        # Glyph in the on-accent colour at about half the circle, so it reads as
        # centred with room around it (2026-10-14: 24 px in a 34 px circle).
        install_themed_icon(page.play_button, "fa5s.play", "on_accent")
        page.play_button.setIconSize(QSize(16, 16))
        timeline_toolbar.addWidget(page.play_button)
        timeline_toolbar.addWidget(page._tool_button("fa5s.step-forward", "下一帧 ({key})", lambda: page._frame_step(False), shortcut="frame_right"))
        yield from _gui_slice.checkpoint()
        page.position_label = QLabel("00:00:00.000")
        page.position_label.setObjectName("timelineTimecode")
        page.position_label.setMinimumWidth(112)
        timeline_toolbar.addWidget(page.position_label)
        yield from _gui_slice.checkpoint()
        page.timecode_input = QLineEdit()
        page.timecode_input.setObjectName("timelineTimecodeInput")
        page.timecode_input.setPlaceholderText("hh:mm:ss.ms")
        page.timecode_input.setText("00:00:00.000")
        yield from _gui_slice.checkpoint()
        page.timecode_input.setFixedWidth(140)  # 128 clipped the first digit
        bind_text(page.timecode_input, '输入时间码并回车跳转（mm:ss.ms 或 hh:mm:ss.ms）', property='toolTip')
        page.timecode_input.returnPressed.connect(page._go_to_timecode)
        timeline_toolbar.addWidget(page.timecode_input)
        yield from _gui_slice.checkpoint()
        # 五十二轮：当前时间/总时长构成读数层级——当前可输入（chip）、总时长 muted。
        page.timeline_duration_label = QLabel("")
        page.timeline_duration_label.setObjectName("timelineDuration")
        bind_text(page.timeline_duration_label, '时间轴总时长（当前时间可编辑跳转）', property='toolTip')
        timeline_toolbar.addWidget(page.timeline_duration_label)
        yield from _gui_slice.checkpoint()
        page.speed_box = StudioComboBox()
        # 80 px: room for 0.75x beside the round arrow chip (68 clipped it).
        page.speed_box.setFixedWidth(80)
        for value in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 4.0, 8.0):
            page.speed_box.addItem(f"{value:g}x", value)
        page.speed_box.setCurrentIndex(page.speed_box.findData(1.0))
        yield from _gui_slice.checkpoint()
        page.speed_box.currentIndexChanged.connect(
            lambda: page._set_speed(float(page.speed_box.currentData()))
        )
        timeline_toolbar.addWidget(page.speed_box)
        # Playback preview size: shrinks decoded frames only. Captions and
        # export keep full resolution; the choice is per machine, not project.
        from PySide6.QtCore import QSettings
        from ..i18n_widgets import add_combo_item
        yield from _gui_slice.checkpoint()
        from ..playback.platform_mpv import preview_scale_value, preview_surface
        page.preview_scale_box = StudioComboBox(page)
        page.preview_scale_box.setObjectName("previewScaleBox")
        for label, value in (("原画", 1.0), ("1/2 画质", 0.5), ("1/4 画质", 0.25)):
            add_combo_item(page.preview_scale_box, label, value)
        yield from _gui_slice.checkpoint()
        # Size to the label in every UI language, not the 180 px field rule.
        page.preview_scale_box.setProperty("fieldWidth", "previewScale")
        page.preview_scale_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        bind_text(page.preview_scale_box, '预览画质：只影响播放预览，字幕和导出不变；大视频播放卡顿时可选 1/2 或 1/4',
                  property='toolTip')
        remembered = preview_scale_value(QSettings("2ByteASR", "2ByteASR").value("studio/preview_scale", 1.0))
        yield from _gui_slice.checkpoint()
        page.preview_scale_box.setCurrentIndex(max(0, page.preview_scale_box.findData(remembered)))
        page.preview_scale_box.currentIndexChanged.connect(
            lambda: page._set_preview_scale(float(page.preview_scale_box.currentData()))
        )
        page._set_preview_scale(remembered, remember=False)
        # The Mac Qt video sink cannot shrink decoding; offer it where it works.
        page.preview_scale_box.setVisible(preview_surface() != "embedded-qt-video-sink")
        yield from _gui_slice.checkpoint()
        timeline_toolbar.addWidget(page.preview_scale_box)
        from . import space_views
        timeline_toolbar.addWidget(space_views.install_button(page))
        timeline_toolbar.addWidget(_icon_label("fa5s.volume-up"))
        page.volume_slider = QSlider(Qt.Orientation.Horizontal)
        page.volume_slider.setRange(0, 100)
        yield from _gui_slice.checkpoint()
        page.volume_slider.setValue(70)
        page.volume_slider.setFixedWidth(72)
        bind_text(page.volume_slider, '播放音量', property='toolTip')
        page.volume_slider.valueChanged.connect(page._set_volume)
        yield from _gui_slice.checkpoint()
        timeline_toolbar.addWidget(page.volume_slider)
        # 2026-11-14 (user, toolbar draft A): an icon and the predicted loudness, not the words.
        from .toolbar_audio_buttons import LoudnessButton
        page.project_loudness_button = LoudnessButton(page)
        from .project_loudness_panel import show_project_loudness
        page.project_loudness_button.clicked.connect(lambda: show_project_loudness(page))
        page._refresh_loudness_button = page.project_loudness_button.refresh
        timeline_toolbar.addWidget(page.project_loudness_button)
        page.audio_diagnostic_button=QPushButton('声音诊断', page)
        page.audio_diagnostic_button.hide()
        bind_text(page.audio_diagnostic_button, '启动最多 120 秒本应用状态诊断；再次点击标记异常，不录音', property='toolTip')
        yield from _gui_slice.checkpoint()
        from ..diagnostics.audio_diagnostic_marker import AudioDiagnosticMarker
        page.audio_diagnostic_marker=AudioDiagnosticMarker(page,page.audio_diagnostic_button)
        timeline_toolbar.addStretch(1)
        timeline_toolbar.addWidget(page._toolbar_divider())
        yield from _gui_slice.checkpoint()
        from .timeline_zoom_slider import TimelineZoomSlider, wheel_modifier_label
        view_start = page._tool_button("fa5s.search-minus", "缩小时间轴", lambda: page._zoom_timeline(1.25))
        page.timeline_zoom_out_button = view_start
        bind_text(view_start, '缩放 −')
        timeline_toolbar.addWidget(view_start)
        # 2026-10-30 (user, draft B): a zoom slider between 缩小 and 放大.
        page.timeline_zoom_slider = TimelineZoomSlider(page)
        yield from _gui_slice.checkpoint()
        timeline_toolbar.addWidget(page.timeline_zoom_slider)
        zoom_in = page._tool_button("fa5s.search-plus", "放大时间轴", lambda: page._zoom_timeline(0.8))
        page.timeline_zoom_in_button = zoom_in
        zoom_in.setText("+")
        for button, title, shortcut in ((view_start, '缩小时间轴', 'timeline_zoom_out'),
                                         (zoom_in, '放大时间轴', 'timeline_zoom_in')):
            bind_text(button, title, property='accessibleName')
            page._shortcut_tooltip(button, title + '（{key} / ' + wheel_modifier_label() + '+滚轮）', shortcut)
        timeline_toolbar.addWidget(zoom_in)
        fit_button = page._tool_button("fa5s.compress-arrows-alt", "时间轴适应窗口", page._fit_timeline)
        yield from _gui_slice.checkpoint()
        page.timeline_fit_button = fit_button
        bind_text(fit_button, '适应窗口')
        for button in (view_start, zoom_in, fit_button):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        timeline_toolbar.addWidget(fit_button)
        page.waveform_toggle = QCheckBox("显示波形")
        yield from _gui_slice.checkpoint()
        page.waveform_toggle.setObjectName("timelineToggleChip")
        page.waveform_toggle.setChecked(True)
        bind_text(page.waveform_toggle, '显示或隐藏紧凑波形轨道', property='toolTip')
        timeline_toolbar.addWidget(page.waveform_toggle)
        page.spectrogram_toggle = QCheckBox("频谱")
        page.spectrogram_toggle.setObjectName("timelineToggleChip")
        bind_text(page.spectrogram_toggle, "在可视范围显示音轨频谱", property="toolTip")
        timeline_toolbar.addWidget(page.spectrogram_toggle)
        page.word_times_toggle = QCheckBox("词时码")
        page.word_times_toggle.setObjectName("timelineToggleChip")
        bind_text(page.word_times_toggle, "显示选中字幕的词起点", property="toolTip")
        timeline_toolbar.addWidget(page.word_times_toggle)
        page.uncertain_edges_toggle = QCheckBox("待核时码")
        page.uncertain_edges_toggle.setObjectName("timelineToggleChip")
        bind_text(page.uncertain_edges_toggle, "标出选中字幕的估计或待核边界", property="toolTip")
        timeline_toolbar.addWidget(page.uncertain_edges_toggle)
        page.sound_event_toggle = QToolButton(page)
        page.sound_event_toggle.setObjectName("timelineSoundEvents")
        page.sound_event_toggle.setCheckable(True)
        bind_text(page.sound_event_toggle, "声音事件")
        bind_text(page.sound_event_toggle, "显示或隐藏独立声音事件", property="toolTip")
        event_menu = create_studio_menu(page.sound_event_toggle, theme_on_show=True)
        from .studio_sound_events import show as show_sound_events
        event_menu.addAction(tr("编辑声音事件…"), lambda: show_sound_events(page))
        page.sound_event_toggle.setMenu(event_menu)
        page.sound_event_toggle.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        timeline_toolbar.addWidget(page.sound_event_toggle)
        yield from _gui_slice.checkpoint()
        page.filmstrip_toggle = QCheckBox('缩略图')
        page.filmstrip_toggle.setObjectName("timelineToggleChip")
        page.filmstrip_toggle.setChecked(True)
        bind_text(page.filmstrip_toggle, '显示视频缩略图；按视口在后台生成，播放时暂停生成', property='toolTip')
        yield from _gui_slice.checkpoint()
        def toggle_filmstrip(checked):
            page.timeline.filmstrip_visible=bool(checked)
            if page.project:page.project.studio_state['video_thumbnails_visible']=bool(checked)
            if not checked:page.timeline._thumbnails.set_view([])
            else: page.timeline.thumbnail_requests_enabled = True  # 重新勾选即恢复请求（2026-09-18 III：打开路径会临时禁用）
            page.timeline.update()
        page.filmstrip_toggle.toggled.connect(toggle_filmstrip)
        timeline_toolbar.addWidget(page.filmstrip_toggle)
        page.follow_playhead_toggle = QCheckBox("跟随播放头")
        yield from _gui_slice.checkpoint()
        page.follow_playhead_toggle.setObjectName("timelineToggleChip")
        page.follow_playhead_toggle.setChecked(True)
        bind_text(page.follow_playhead_toggle, '未开启持续居中时：开启则连续跟随，关闭则仅越界翻页。字幕选择保持不变。', property='toolTip')
        page.follow_playhead_toggle.toggled.connect(page._follow_toggle_changed)
        yield from _gui_slice.checkpoint()
        timeline_toolbar.addWidget(page.follow_playhead_toggle)
        # 2026-11-12 (user, draft B split in two): locate / start / end stay
        # here as icons; the 当前字幕 pill left of the transport holds the
        # number and the single-cue edits (built below). Words live in tooltips
        # so the transport keeps its place under the video.
        page.selection_center_toggle = page._tool_button(
            'fa5s.bullseye', '播放头持续居中 · 开启后时间轴随播放平滑滚动，记住开关状态；手动浏览时暂让位，继续播放后恢复。',
            lambda: None)
        page.selection_center_toggle.setCheckable(True)
        from .subtitle_navigation import PREFERENCE
        page.selection_center_toggle.setChecked(page._studio_preferences().get(PREFERENCE, True) is not False)
        page.selection_center_toggle.toggled.connect(page._playhead_center_changed)
        bind_text(page.selection_center_toggle, '播放头持续居中', property='accessibleName')
        page.cue_start_button = page._tool_button(
            'ph.arrow-line-left-bold', '跳到当前字幕起点 · {key} 在起点和终点之间往返',
            page._jump_current_subtitle_start, shortcut='jump_cue_boundary')
        bind_text(page.cue_start_button, '跳到当前字幕起点', property='accessibleName')
        page.cue_end_button = page._tool_button(
            'ph.arrow-line-right-bold', '跳到当前字幕终点 · {key} 在起点和终点之间往返',
            page._jump_current_subtitle_end, shortcut='jump_cue_boundary')
        bind_text(page.cue_end_button, '跳到当前字幕终点', property='accessibleName')
        for button in (page.selection_center_toggle, page.cue_start_button, page.cue_end_button):
            timeline_toolbar.addWidget(button)
        # The start/end toggle stays the Alt+J command; its own button left the bar.
        page.cue_boundary_button = page._tool_button('fa5s.exchange-alt', '跳转到当前字幕起点／终点 ({key})',
                                                    page._jump_current_subtitle_boundary, shortcut='jump_cue_boundary')
        page.cue_boundary_button.setParent(page)
        page.cue_boundary_button.hide()
        # 2026-11-14 (user, toolbar draft A): a drawn icon that shows the group's state, and its size.
        from .toolbar_audio_buttons import SecondaryRolesButton
        page.secondary_group_button = SecondaryRolesButton(page)
        page.secondary_group_button.setAccessibleName(tr('次要角色：展开、收起或隐藏'))
        secondary_menu = create_studio_menu(page.secondary_group_button, theme_on_show=True)
        roles_menu = create_studio_menu(secondary_menu, theme_on_show=True)
        def update_secondary_menu():
            secondary_menu.clear()
            timeline = getattr(page, 'timeline', None)
            if timeline is None or not timeline._group_members:
                secondary_menu.addAction(tr('没有次要角色分组')).setEnabled(False)
                return
            expanded = timeline._group_expanded
            secondary_menu.addAction(tr('收起次要角色') if expanded else tr('展开次要角色'),
                                    lambda: timeline.set_group_expanded(not expanded))
            from ..recognition.speaker_roles import GROUP_KEY
            hidden = timeline._group_header_state()[0]
            secondary_menu.addAction(tr('恢复显示次要角色') if hidden else tr('一键隐藏次要角色'),
                                    lambda: page._subtitle_visibility_changed(GROUP_KEY, hidden))
            roles_menu.clear()
            roles_menu.setTitle(tr('角色显示（原文和译文）'))
            secondary_menu.addMenu(roles_menu)
            from .studio_cue_table import _speaker_name
            visible = page.project.studio_state.get('subtitle_track_visibility', {})
            for speaker in timeline._group_members:
                action = roles_menu.addAction(_speaker_name(page.project,speaker))
                action.setCheckable(True)
                action.setChecked(visible.get('speaker:'+speaker,True))
                action.toggled.connect(lambda shown,speaker=speaker:
                    page._subtitle_visibility_changed('speaker:'+speaker,shown))
        secondary_menu.aboutToHide.connect(lambda: QTimer.singleShot(0, page.secondary_group_button.refresh))
        set_click_menu(page.secondary_group_button, secondary_menu, update_secondary_menu)
        timeline_toolbar.addWidget(page.secondary_group_button)
        page.snap_toggle = QCheckBox("吸附")
        page.snap_toggle.setObjectName("timelineToggleChip")
        page.snap_toggle.setChecked(True)
        yield from _gui_slice.checkpoint()
        page._shortcut_tooltip(page.snap_toggle, '拖动字幕时吸附到播放头、相邻边界和静音点（快捷键 {key}）', 'toggle_snap')
        page.snap_toggle.toggled.connect(page._toggle_timeline_snap)
        timeline_toolbar.addWidget(page.snap_toggle)
        precision = page._tool_button('fa5s.ruler-horizontal',
            '精细打轴 · 波形左键设入点，右键设出点，拖曳设区间，中键移动播放头', lambda: None)
        precision.setCheckable(True)
        bind_text(precision, '精细打轴', property='accessibleName')
        page.precise_timing_toggle = precision
        timeline_toolbar.addWidget(precision)
        for toggle, icon_name in ((page.waveform_toggle, 'fa5s.wave-square'), (page.filmstrip_toggle, 'fa5s.film'),
                                  (page.follow_playhead_toggle, 'fa5s.crosshairs'), (page.snap_toggle, 'fa5s.magnet')):
            # 2026-10-30 (user, draft B): an "on" switch shows its icon in the accent,
            # like the selected edit tool. The check box never asks its icon for the On state.
            def tint(checked, toggle=toggle, icon_name=icon_name):
                install_themed_icon(toggle, icon_name, 'accent' if checked else 'secondary')
            tint(toggle.isChecked())
            toggle.toggled.connect(tint)
            toggle.setIconSize(QSize(18, 18))
            toggle.setProperty('iconOnly', True)
        yield from _gui_slice.checkpoint()
        from ..exports.frame_export_ui import install_frame_button
        install_frame_button(page, timeline_toolbar)
        from ..cover.cover_studio import install_cover_button
        install_cover_button(page, timeline_toolbar)
        if getattr(page, 'ruler_button', None) is not None:
            timeline_toolbar.addWidget(page.ruler_button)  # 2026-12-03: rulers' switches (design B)
        yield from _gui_slice.checkpoint()
        for button in (page.save_frame_button, page.make_cover_button):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setIconSize(QSize(18, 18))
        bind_text(page.make_cover_button, '制作封面：当前截图、新建封面或选择模板', property='toolTip')
        yield '时间轴工具栏'
        page.timeline_options_button = page._tool_button('fa5s.sliders-h', '时间轴显示选项', None)
        yield from _gui_slice.checkpoint()
        options_menu = create_studio_menu(page.timeline_options_button, theme_on_show=True)

        def update_options_menu():
            options_menu.clear()
            # 2026-11-10 (user): this menu only says how the timeline looks.
            options_menu.addAction(page.selection_center_toggle.accessibleName(), page.selection_center_toggle.click)
            from .studio_speaker_roles import group_actions
            if page.project is not None:
                group_actions(page, options_menu)
            for toggle in (page.waveform_toggle, page.filmstrip_toggle, page.follow_playhead_toggle, page.snap_toggle):
                shown = options_menu.addAction(toggle.accessibleName())  # no icon: the check mark shows
                shown.setCheckable(True)
                shown.setChecked(toggle.isChecked())
                shown.setToolTip(toggle.toolTip())
                shown.toggled.connect(toggle.setChecked)

        yield from _gui_slice.checkpoint()
        options_menu.setToolTipsVisible(True)
        set_click_menu(page.timeline_options_button, options_menu, update_options_menu)
        timeline_toolbar.addWidget(page.timeline_options_button)
        # Keep the functional command groups stable. Single-cue
        # commands move into a menu without changing their callbacks.
        # Marked by a property, not found by tooltip: tooltips name the current key.
        # Ripple merges and delete stay on the bar in the 当前字幕 pill; the
        # 更多 menu still lists every single-cue command in its old order.
        cue_pill_commands = cue_commands[2:]
        cue_menu_sources = (*cue_commands, page.smart_align_button, page.loop_cue_button,
                            page.ai_optimize_button, page.reasr_button)
        for button in cue_menu_sources:
            if button not in cue_pill_commands:
                button.setProperty('cueMenuCommand', True)
        yield from _gui_slice.checkpoint()
        hidden_timeline=[]
        for i in range(timeline_toolbar.count()):
            widget=timeline_toolbar.itemAt(i).widget()
            if isinstance(widget,QToolButton) and widget.property('cueMenuCommand'):
                hidden_timeline.append(widget)
        for widget in hidden_timeline:
            timeline_toolbar.removeWidget(widget);widget.setParent(page);widget.hide()
        page._timeline_overflow_widgets=hidden_timeline
        yield from _gui_slice.checkpoint()
        # The AI ones (修轴 / 优化 / 重识别) are reached from the「AI 工具」menu.
        ai_cue_buttons = {page.smart_align_button, page.ai_optimize_button, page.reasr_button}
        cue_menu=create_studio_menu(page.cue_more_button, theme_on_show=True)
        def update_cue_menu():
            cue_menu.clear()
            # 2026-11-10 (user): three groups — editing the current subtitle,
            # subtitle layout, media and transitions. AI commands live in the
            # 「AI 工具」menu; new tracks come from the "+" above the track names.
            from ..design.rich_menu import add_header
            from .studio_widgets import _icon
            add_header(cue_menu, tr('编辑当前字幕'))
            for source in cue_menu_sources:
                if source in ai_cue_buttons:
                    continue
                action=cue_menu.addAction(source.icon(),source.toolTip())
                action.setEnabled(source.isEnabled())
                action.triggered.connect(lambda _checked=False, button=source:button.click())
            cue_menu.addSeparator()
            add_header(cue_menu, tr('排版'))
            control = page.auto_stacking_toggle
            action = cue_menu.addAction(control.text())
            action.setCheckable(True)
            action.setChecked(control.isChecked())
            action.setEnabled(page.project is not None)
            action.setToolTip(control.toolTip())
            action.toggled.connect(control.setChecked)
            fill_stacking_menu(cue_menu)
            cue_menu.addSeparator()
            add_header(cue_menu, tr('素材与转场'))
            cue_menu.addAction(_icon('fa5s.photo-video'), tr('打开媒体池'), page.media_pool_button.click)
            cue_menu.addAction(_icon('fa5s.film'), tr('镜头检测…'), page.shot_review_button.click)
            transitions = page.transition_button.menu()
            transitions.setTitle(page.transition_button.toolTip())
            transitions.setIcon(_icon('fa5s.adjust'))
            cue_menu.addMenu(transitions)
        yield from _gui_slice.checkpoint()
        set_click_menu(page.cue_more_button, cue_menu, update_cue_menu)
        timeline_toolbar.removeWidget(page.position_label);page.position_label.hide()
        yield from _gui_slice.checkpoint()
        # Stripped groups leave empty dividers; one delimiter at each side of
        # transport is enough and avoids isolated vertical lines.
        for i in reversed(range(timeline_toolbar.count())):
            widget=timeline_toolbar.itemAt(i).widget()
            if isinstance(widget,QFrame) and not isinstance(widget,QLabel):
                timeline_toolbar.removeWidget(widget);widget.hide()
        timeline_toolbar.insertStretch(timeline_toolbar.indexOf(page.cue_more_button)+1,1)
        # 「当前字幕」 pill: which subtitle, then the ripple merges and delete.
        page.cue_capsule_badge = QLabel('#—')
        page.cue_capsule_badge.setObjectName('timelineCueBadge')
        page.cue_capsule_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bind_text(page.cue_capsule_badge, '当前字幕在列表中的序号；未选中时按钮不可用', property='toolTip')
        cue_pill = (page.cue_capsule_badge, *cue_pill_commands)
        page._cue_capsule_buttons = (page.cue_start_button,
                                     page.cue_end_button, *cue_pill_commands)
        cue_pill_commands[-1].setProperty('danger', True)
        for widget in cue_pill_commands:
            timeline_toolbar.removeWidget(widget)
        pill_index = timeline_toolbar.indexOf(transport_start)
        for offset, widget in enumerate(cue_pill):
            timeline_toolbar.insertWidget(pill_index + offset, widget)
        # 2026-12-12 (user): new layers (文字 / 形状 / 画笔 / 图层) are made from here, not only from the media pool.
        from . import timeline_new_layer
        new_layers = timeline_new_layer.build(page)
        for offset, widget in enumerate(new_layers):
            timeline_toolbar.insertWidget(pill_index + offset, widget)
        page._sync_cue_capsule()
        timeline_toolbar.setSpacing(4)
        yield from _gui_slice.checkpoint()
        page._timeline_command_layout = timeline_toolbar
        for index in range(timeline_toolbar.count()):
            widget = timeline_toolbar.itemAt(index).widget()
            if isinstance(widget, QPushButton):
                widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            if isinstance(widget, QCheckBox):
                widget.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        # Icon-only switches (2026-10-21): the name moves to the accessible
        # name; the tooltip and the 时间轴选项 menu spell it out.
        for toggle, name in ((page.waveform_toggle, '波形'), (page.filmstrip_toggle, '缩略图'),
                             (page.follow_playhead_toggle, '跟随播放头'), (page.snap_toggle, '自动吸附')):
            toggle.setText('')
            bind_text(toggle, name, property='accessibleName')
        from .studio_toolbar_layout import install_command_groups
        yield from _gui_slice.checkpoint()
        # Keep the complete zoom group visible, wrapping together when needed.
        navigation = (page.selection_center_toggle, page.cue_start_button, page.cue_end_button,
                      page.secondary_group_button)
        for widget in navigation:
            timeline_toolbar.removeWidget(widget)
        navigation_index = timeline_toolbar.indexOf(page.waveform_toggle)
        for offset, widget in enumerate(navigation):
            timeline_toolbar.insertWidget(navigation_index + offset, widget)
        install_command_groups(page,timeline_layout,timeline_toolbar,transport_start,view_start,
                               toggles_start=page.waveform_toggle, output_start=page.save_frame_button,
                               navigation_start=page.selection_center_toggle, cue_start=page.cue_capsule_badge,
                               layers_start=new_layers[0], shrink={'layers': new_layers[:timeline_new_layer.QUICK]},
                               fold=("display", "layers", "cue"),
                               # 8 px between the pills, not 16 (2026-12-14): with the shorter zoom
                               # slider that is the room 「图层」's buttons need on a 1920 window.
                               gap=8)
        page.clip_selection_count.hide()  # grouped while visible; shown with a count
        # The transport pill sits under the video, not the bar's middle.
        from .studio_toolbar_layout import centre_on
        centre_on(page, page.video)
        page.timeline = WaveformTimeline()
        page.timeline._fx_page = page
        page.timeline.setAcceptDrops(True)
        page.timeline.set_center_playhead_mode(page._playhead_centered())
        yield from _gui_slice.checkpoint()
        from .source_timeline_drop import SourceTimelineDrop
        page.source_timeline_drop = SourceTimelineDrop(page)
        from .quick_command_palette import install_editor_tools
        install_editor_tools(page)
        page.timeline.interaction_changed.connect(
            page._resource_governor.set_dragging
        )
        page.timeline.cue_selected.connect(page._timeline_cue_clicked)
        page.timeline.cue_start_requested.connect(page._timeline_jump_to_cue_start)
        def toggle_precision(checked):
            page.timeline.waveform_timing.enabled = checked
            page.timeline.waveform_timing.cancel()
            if checked:
                page.waveform_toggle.setChecked(True)
            page.timeline.update()
        page.precise_timing_toggle.toggled.connect(toggle_precision)
        yield from _gui_slice.checkpoint()
        page.timeline.subtitle_visibility_changed.connect(page._subtitle_visibility_changed)
        page.timeline.subtitle_lock_changed.connect(page._schedule_autosave)
        page.timeline.selection_changed.connect(page._timeline_selection_changed)
        page.timeline.group_move_committed.connect(page._move_selected_clip_group)
        yield from _gui_slice.checkpoint()
        page.timeline.group_copy_committed.connect(page._copy_selected_clip_group)
        from ..timeline.subtitle_track_drag import reorder_subtitle_track
        page.timeline.speaker_track_reorder_requested.connect(
            lambda source, target: reorder_subtitle_track(page, source, target))
        def show_clip_count(n):
            # Hidden while empty so it takes no room left of the transport.
            bind_text(page.clip_selection_count, '已选 {count} 个片段', count=n) if n else page.clip_selection_count.clear()
            page.clip_selection_count.setVisible(bool(n))
        page.timeline.selection_count_changed.connect(show_clip_count)
        from .studio_transition_ui import set_length, show_length, show_properties
        page.timeline.transition_selected.connect(lambda key:show_properties(page,key))
        page.timeline.transition_length_preview.connect(lambda key, ms: show_length(page, key, ms))
        page.timeline.transition_length_committed.connect(lambda key, ms: set_length(page, key, ms))
        yield from _gui_slice.checkpoint()
        from .timeline_scrub import TimelineScrub
        page._timeline_scrub = TimelineScrub(page)
        page.timeline.seek_requested.connect(page._timeline_scrub.request)
        page.timeline.scrub_finished.connect(page._timeline_scrub.finish)
        yield from _gui_slice.checkpoint()
        page.timeline.scrub_cancelled.connect(page._timeline_scrub.cancel)
        page.timeline.snap_changed.connect(page.snap_toggle.setChecked)
        page.timeline_zoom_slider.attach(page.timeline)
        from .studio_timing_preview import CueTimingPreview
        yield from _gui_slice.checkpoint()
        page._cue_timing_preview = CueTimingPreview(page)
        page.timeline.timing_edit_started.connect(page._cue_timing_preview.start)
        page.timeline.timing_preview_changed.connect(page._cue_timing_preview.update)
        page.timeline.timing_edit_committed.connect(lambda values: page.cue_controller.commit_timeline_edit(values))
        yield from _gui_slice.checkpoint()
        page.timeline.timing_edit_finished.connect(page._cue_timing_preview.finish)
        page.timeline.speaker_changed.connect(page._timeline_speaker_changed)
        page.timeline.context_menu_requested.connect(page._show_timeline_menu)
        from .studio_translation_edit import sync_editor_layer
        yield from _gui_slice.checkpoint()
        page.timeline.subtitle_layer_changed.connect(lambda _layer: sync_editor_layer(page, explicit=True))
        page.timeline.razor_split_requested.connect(page._split_at)
        page.timeline.merge_pair_requested.connect(page._merge_pair_clicked)
        page.timeline.video_razor_requested.connect(page._razor_video_at)
        yield from _gui_slice.checkpoint()
        page.timeline.video_clip_razor_requested.connect(page._razor_video_clip_at)
        page.timeline.audio_clip_razor_requested.connect(page._razor_audio_clip_at)
        from ..projects.project_range import set_range
        page.timeline.range_edit_committed.connect(lambda start, end: set_range(page.project, start, end, page.undo_stack) if page.project else None)
        yield from _gui_slice.checkpoint()
        page.timeline.edit_blocked.connect(page.save_state.setText)
        page.timeline.video_lock_toggled.connect(page._toggle_video_lock)
        page.timeline.video_track_action_requested.connect(page._video_track_action)
        from .nested_sequence_ui import open_nested_sequence
        page.timeline.nested_sequence_requested.connect(lambda track, clip: open_nested_sequence(page, track, clip))
        page.timeline.audio_track_action_requested.connect(page._audio_track_action)
        from .timeline_track_gain import connect as connect_track_gain
        connect_track_gain(page)
        yield from _gui_slice.checkpoint()
        from ..timeline.studio_track_delete import delete_track, track_menu
        page.timeline.track_delete_requested.connect(lambda kind,track_id:delete_track(page,kind,track_id))
        page.timeline.track_menu_requested.connect(lambda kind,track_id,pos:track_menu(page,kind,track_id,pos))
        page.timeline.video_track_menu_requested.connect(page._show_video_track_menu)
        yield from _gui_slice.checkpoint()
        page.timeline.video_clip_selected.connect(page._video_clip_selected)
        page.timeline.match_frame_requested.connect(page._match_frame)
        page.timeline.video_clip_move_committed.connect(page._video_clip_move_committed)
        page.timeline.video_track_reorder_requested.connect(page._video_track_reorder_to)
        page.timeline.video_clip_reassign_committed.connect(page._video_clip_reassign_committed)
        yield from _gui_slice.checkpoint()
        page.timeline.video_segment_lift_requested.connect(page._video_segment_lift_requested)
        page.timeline.video_track_swap_requested.connect(page._video_track_swap_requested)
        page.timeline.video_clip_trim_committed.connect(page._video_clip_trim_committed)
        page.timeline.audio_clip_trim_committed.connect(page._audio_clip_trim_committed)
        page.timeline.candidate_clicked.connect(page._on_candidate_clicked)
        yield from _gui_slice.checkpoint()
        highlight.preview_requested.connect(lambda flag: page._on_candidate_clicked(highlight.current_id(), bool(flag)))
        highlight.context_requested.connect(page._highlight_context)
        highlight.edit_requested.connect(page._edit_highlight_range)
        highlight.source_changed.connect(page._change_highlight_source)
        yield from _gui_slice.checkpoint()
        highlight.add_to_bin_requested.connect(lambda cue_id: page._set_candidate_status(cue_id, "accepted"))
        highlight.ignore_requested.connect(lambda cue_id: page._set_candidate_status(cue_id, "ignored"))
        highlight.remove_from_bin_requested.connect(page._remove_candidate_from_bin)
        highlight.candidate_move_requested.connect(page._move_candidate_in_bin)
        yield from _gui_slice.checkpoint()
        highlight.clear_bin_requested.connect(page._clear_candidate_bin)
        highlight.generate_requested.connect(page._generate_highlight_edit)
        highlight.restore_requested.connect(page._restore_full_sequence)
        highlight.analyze_requested.connect(page._analyze_highlights)
        yield from _gui_slice.checkpoint()
        highlight.cancel_requested.connect(page._cancel_highlight_analysis)
        highlight.xml_selected.connect(page._import_danmaku_xml)
        highlight.xml_unbind_requested.connect(page._unbind_danmaku_xml)
        highlight.add_mark_in_out_requested.connect(page._add_io_candidate)
        yield from _gui_slice.checkpoint()
        # 四十四轮：自动剪口播气口。
        highlight.autocut_detect_requested.connect(page._detect_autocut_silence)
        highlight.autocut_apply_requested.connect(page._apply_autocut)
        highlight.autocut_cancel_requested.connect(page._cancel_autocut)
        highlight.autocut_preview_requested.connect(page._preview_autocut_seam)
        # 任务包 4：AI 文稿粗剪控制栏接通。
        rc_bar = highlight.rough_cut_bar
        rc_bar.linked_cut_toggled.connect(page._on_rough_cut_linked_toggled)
        rc_bar.ai_analyze_requested.connect(page._run_ai_rough_cut)
        rc_bar.keep_highlights_requested.connect(page._rough_cut_keep_highlights)
        rc_bar.cut_background_requested.connect(page._rough_cut_background_speaker)
        rc_bar.seam_preview_toggled.connect(page._toggle_rough_cut_seam_preview)
        rc_bar.apply_cut_requested.connect(page._apply_rough_cut)
        rc_bar.clear_marks_requested.connect(page._clear_rough_cut_marks)
        rc_bar.reason_toggled.connect(page._toggle_rough_cut_reason)
        rc_bar.gap_toggled.connect(page._toggle_rough_cut_gap)
        yield from _gui_slice.checkpoint()
        page.timeline.text_edit_committed.connect(page._timeline_text_edited)
        # 2026-10-22: Ctrl+Enter in the inline editor splits at the text cursor.
        page.timeline.text_split_requested.connect(
            lambda cue_id, position, point: page.cue_controller.split_at_text(cue_id, position, point))
        page.waveform_toggle.toggled.connect(page.timeline.set_waveform_visible)
        page.spectrogram_toggle.toggled.connect(page.timeline.set_spectrogram_visible)
        page.word_times_toggle.toggled.connect(page.timeline.set_word_times_visible)
        page.uncertain_edges_toggle.toggled.connect(page.timeline.set_uncertain_edges_visible)
        page.sound_event_toggle.toggled.connect(page.timeline.set_sound_events_visible)
        # 2026-11-09 (user, redesign): whole-project overview strip.
        from .timeline_overview import TimelineOverview
        yield from _gui_slice.checkpoint()
        page.timeline_overview = TimelineOverview(page, page.timeline)
        timeline_layout.addWidget(page.timeline_overview)
        timeline_layout.addWidget(page.timeline, 1)
        from .timeline_add_track import install_add_track_button
        yield from _gui_slice.checkpoint()
        install_add_track_button(page)
        # 2026-12-10: 轨道高度 next to "+" (replaces the right-edge grips).
        from .timeline_track_height import install_track_height_button
        install_track_height_button(page)
        # The toolbar layout (SetMinimumSize) derives the host minimum from
        # the toolbar and the timeline; no fixed floor (2026-10-22).
        # 2026-11-09 (user: tracks squeezed): height changes above the
        # timeline (window resize, notice bars) go to the video area; the
        # timeline keeps the height it was given or the user dragged.
        page.workspace_splitter.setStretchFactor(0, 1)
        page.workspace_splitter.setStretchFactor(1, 0)
        yield from _gui_slice.checkpoint()
        page.workspace_splitter.setSizes([560, 380])
        from .panel_layout_ui import install as install_panel_layout
        install_panel_layout(page)
        yield '时间轴'
        workspace_layers = QStackedLayout(page.workspace_host)
        workspace_layers.setContentsMargins(0, 0, 0, 0)
        yield from _gui_slice.checkpoint()
        # These pages are mutually exclusive. A raised alien QWidget cannot
        # occlude the native mpv child on Windows. Hide the inactive subtree.
        workspace_layers.setStackingMode(QStackedLayout.StackingMode.StackOne)
        page.workspace_layers = workspace_layers
        workspace_layers.addWidget(page.workspace_splitter)
        outer.addWidget(page.workspace_host, 1)
        yield from _gui_slice.checkpoint()
        page.export_workspace = None

        page.studio_empty = QFrame(page.workspace_host)
        page.studio_empty.setObjectName("studioEmptyState")
        empty_layout = QVBoxLayout(page.studio_empty)
        yield from _gui_slice.checkpoint()
        empty_layout.setContentsMargins(0, 0, 0, 0)
        page.project_library_scroll = QScrollArea()
        page.project_library_scroll.setObjectName("projectLibraryScroll")
        page.project_library_scroll.setWidgetResizable(True)
        yield from _gui_slice.checkpoint()
        page.project_library_scroll.setFrameShape(QFrame.Shape.NoFrame)
        page.project_library_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        library_page = QWidget()
        library_page.setObjectName("projectLibraryPage")
        yield from _gui_slice.checkpoint()
        page.project_library_scroll.viewport().setObjectName("projectLibraryViewport")
        library_layout = QVBoxLayout(library_page)
        library_layout.setContentsMargins(42, 24, 42, 48)
        library_layout.setSpacing(16)
        yield from _gui_slice.checkpoint()
        page.project_library_scroll.setWidget(library_page)
        empty_layout.addWidget(page.project_library_scroll)

        # Brand/header area mirrors the selected Project Library reference:
        # product identity first, then the resume action and recent projects.
        yield '工程库布局'
        page.project_library_header = QFrame()
        yield from _gui_slice.checkpoint()
        page.project_library_header.setObjectName("projectLibraryHeader")
        page.project_library_header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        header_layout = QVBoxLayout(page.project_library_header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        yield from _gui_slice.checkpoint()
        header_layout.setSpacing(14)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        from ..app.main_ui_branding import HeaderMascot
        yield from _gui_slice.checkpoint()
        page.project_library_mascot = HeaderMascot(full_artwork=True)
        page.project_library_mascot.setParent(page.project_library_header)
        page.project_library_mascot.hide()
        brand_text = QVBoxLayout()
        yield from _gui_slice.checkpoint()
        brand_text.setSpacing(1)
        page.project_library_brand = QLabel()
        bind_text(page.project_library_brand, "工程库")
        page.project_library_brand.setObjectName("projectLibraryBrand")
        brand_text.addWidget(page.project_library_brand)
        yield from _gui_slice.checkpoint()
        page.project_library_brand_meta = QLabel()
        bind_text(page.project_library_brand_meta, "继续编辑，或开始新的字幕创作。")
        page.project_library_brand_meta.setObjectName("projectLibraryBrandMeta")
        brand_text.addWidget(page.project_library_brand_meta)
        brand_row.addLayout(brand_text, 0)
        yield from _gui_slice.checkpoint()
        brand_row.addStretch(1)
        header_actions = QWidget()
        header_actions.setObjectName("projectLibraryHeaderActions")
        header_actions.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        yield from _gui_slice.checkpoint()
        header_actions_layout = QHBoxLayout(header_actions)
        header_actions_layout.setContentsMargins(0, 0, 0, 0)
        header_actions_layout.setSpacing(10)
        page.project_import_button = QPushButton("导入工程")
        yield from _gui_slice.checkpoint()
        page.project_import_button.setObjectName("hubToolbarButton")
        install_themed_icon(page.project_import_button, "fa5s.folder-open")
        page.project_import_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.project_import_button.setMinimumHeight(42)
        yield from _gui_slice.checkpoint()
        page.project_import_button.setMinimumWidth(118)
        page.project_import_button.clicked.connect(page.open_project_dialog)
        header_actions_layout.addWidget(page.project_import_button)
        page.project_new_button = QPushButton("新建工程")
        yield from _gui_slice.checkpoint()
        page.project_new_button.setObjectName("hubPrimary")
        install_themed_icon(page.project_new_button, "fa5s.file-video", "on_accent")
        page.project_new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.project_new_button.setMinimumHeight(42)
        yield from _gui_slice.checkpoint()
        page.project_new_button.setMinimumWidth(132)
        page.project_new_button.clicked.connect(page._create_blank_studio)
        header_actions_layout.addWidget(page.project_new_button)
        brand_row.addWidget(header_actions, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        yield from _gui_slice.checkpoint()
        header_layout.addLayout(brand_row)
        intro_row = QVBoxLayout()
        intro_row.setSpacing(3)
        page.project_library_eyebrow = QLabel("工程库")
        yield from _gui_slice.checkpoint()
        page.project_library_eyebrow.setObjectName("projectLibraryEyebrow")
        page.project_library_eyebrow.setParent(page.project_library_header)
        page.project_library_eyebrow.hide()
        page.project_library_title = QLabel()
        bind_text(page.project_library_title, "继续字幕编辑")
        yield from _gui_slice.checkpoint()
        page.project_library_title.setObjectName("projectLibraryTitle")
        page.project_library_title.setParent(page.project_library_header)
        page.project_library_title.hide()
        page.project_library_subtitle = QLabel()
        bind_text(page.project_library_subtitle, "打开已有工程，继续编辑字幕。")
        yield from _gui_slice.checkpoint()
        page.project_library_subtitle.setObjectName("projectLibrarySubtitle")
        page.project_library_subtitle.setParent(page.project_library_header)
        page.project_library_subtitle.hide()
        library_layout.addWidget(page.project_library_header)
        yield from _gui_slice.checkpoint()

        yield '工程库标题'
        page.resume_hero = QFrame()
        page.resume_hero.setObjectName("resumeProjectCard")
        page.resume_hero.setMinimumHeight(280)
        yield from _gui_slice.checkpoint()
        page.resume_hero.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        resume_layout = QHBoxLayout(page.resume_hero)
        resume_layout.setContentsMargins(22, 16, 16, 16)
        resume_layout.setSpacing(18)
        yield from _gui_slice.checkpoint()
        page.resume_info = QFrame()
        page.resume_info.setObjectName("resumeProjectInfo")
        page.resume_info.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        page.resume_info.setMinimumWidth(260)
        yield from _gui_slice.checkpoint()
        resume_info_layout = QVBoxLayout(page.resume_info)
        resume_info_layout.setContentsMargins(8, 8, 8, 8)
        resume_info_layout.setSpacing(12)
        # Center the copy beside the cover instead of leaving a gap under it.
        resume_info_layout.addStretch(1)
        yield from _gui_slice.checkpoint()
        page.resume_eyebrow = QLabel("最近编辑")
        page.resume_eyebrow.setObjectName("resumeProjectEyebrow")
        resume_info_layout.addWidget(page.resume_eyebrow)
        page.resume_title = QLabel("还没有打开过工程")
        yield from _gui_slice.checkpoint()
        page.resume_title.setObjectName("resumeProjectTitle")
        page.resume_title.setWordWrap(True)
        page.resume_title.setMinimumHeight(44)
        resume_info_layout.addWidget(page.resume_title)
        yield from _gui_slice.checkpoint()
        page.resume_meta = QLabel("导入视频或打开 .2byteproj，开始你的第一批字幕。")
        page.resume_meta.setObjectName("resumeProjectMeta")
        page.resume_meta.setWordWrap(True)
        resume_info_layout.addWidget(page.resume_meta)
        yield from _gui_slice.checkpoint()
        # Real project state as a semantic pill; the source file stays plain text.
        resume_status_row = QHBoxLayout()
        resume_status_row.setSpacing(10)
        page.resume_status_pill = QLabel("")
        page.resume_status_pill.setObjectName("resumeProjectStatusPill")
        yield from _gui_slice.checkpoint()
        page.resume_status_pill.hide()
        resume_status_row.addWidget(page.resume_status_pill, 0, Qt.AlignmentFlag.AlignVCenter)
        page.resume_status = QLabel("等待开始")
        page.resume_status.setObjectName("resumeProjectStatus")
        yield from _gui_slice.checkpoint()
        page.resume_status.setWordWrap(True)
        resume_status_row.addWidget(page.resume_status, 1)
        resume_info_layout.addLayout(resume_status_row)
        resume_actions = QHBoxLayout()
        yield from _gui_slice.checkpoint()
        resume_actions.setSpacing(8)
        page.resume_continue_button = QPushButton("继续编辑")
        page.resume_continue_button.setObjectName("hubPrimary")
        install_themed_icon(page.resume_continue_button, "fa5s.play", "on_accent")
        yield from _gui_slice.checkpoint()
        page.resume_continue_button.setEnabled(False)
        page.resume_continue_button.clicked.connect(lambda: page._open_recent_project_card(getattr(page, "_resume_target", "")))
        resume_actions.addWidget(page.resume_continue_button)
        page.resume_details_button = QPushButton("查看详情")
        yield from _gui_slice.checkpoint()
        page.resume_details_button.setObjectName("hubSecondary")
        page.resume_details_button.setEnabled(False)
        page.resume_details_button.clicked.connect(lambda: page._show_recent_project_details(getattr(page, "_resume_target", "")))
        resume_actions.addWidget(page.resume_details_button)
        yield from _gui_slice.checkpoint()
        resume_actions.addStretch(1)
        resume_info_layout.addLayout(resume_actions)
        resume_info_layout.addStretch(1)
        resume_layout.addWidget(page.resume_info, 1)
        yield from _gui_slice.checkpoint()
        page.resume_preview = QFrame()
        page.resume_preview.setObjectName("resumeProjectPreview")
        page.resume_preview.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        preview_grid = QGridLayout(page.resume_preview)
        yield from _gui_slice.checkpoint()
        preview_grid.setContentsMargins(0, 0, 0, 0)
        preview_grid.setSpacing(0)
        page.resume_preview_image = CoverPreviewLabel()
        page.resume_preview_image.setObjectName("resumeProjectPreviewImage")
        yield from _gui_slice.checkpoint()
        page.resume_preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page.resume_preview_image.set_corner_radius(10)
        page.resume_preview_image.set_fit_mode("contain")
        page.resume_preview_image.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        yield from _gui_slice.checkpoint()
        preview_grid.addWidget(page.resume_preview_image, 0, 0)
        resume_layout.addWidget(page.resume_preview, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        library_layout.addWidget(page.resume_hero)

        library_toolbar = QHBoxLayout()
        yield from _gui_slice.checkpoint()
        library_toolbar.setSpacing(10)
        page.all_projects_heading = QLabel("最近工程")
        page.all_projects_heading.setObjectName("projectLibrarySectionTitle")
        page.all_projects_heading.setAlignment(Qt.AlignmentFlag.AlignLeft)
        yield from _gui_slice.checkpoint()
        library_toolbar.addWidget(page.all_projects_heading)
        library_toolbar.addStretch(1)
        # 五十二轮：排序/搜索/视图切换统一为一个 toolbar——同高(40)、同圆角(10)、
        # 同基线，整组不再高低不齐。
        page.project_sort = StudioComboBox()
        page.project_sort.setObjectName("projectSort")
        yield from _gui_slice.checkpoint()
        page.project_sort.setMinimumHeight(40)
        page.project_sort.setMinimumWidth(128)
        page.project_sort.addItem("最近使用", "recent")
        page.project_sort.addItem("最近创建", "created")
        yield from _gui_slice.checkpoint()
        page.project_sort.addItem("名称", "name")
        page.project_sort.currentIndexChanged.connect(lambda _index: page._refresh_studio_empty_state())
        library_toolbar.addWidget(page.project_sort)
        page.project_search = QLineEdit()
        yield from _gui_slice.checkpoint()
        page.project_search.setObjectName("projectLibrarySearch")
        bind_text(page.project_search, '搜索工程...', property='placeholderText')
        page.project_search.setClearButtonEnabled(True)
        page.project_search.setMinimumHeight(40)
        yield from _gui_slice.checkpoint()
        page.project_search.setMaximumWidth(280)
        search_action = page.project_search.addAction(_icon("fa5s.search"), QLineEdit.ActionPosition.LeadingPosition)
        install_themed_icon(search_action, "fa5s.search", "muted")
        page.project_search.textChanged.connect(lambda _text: page._refresh_studio_empty_state())
        yield from _gui_slice.checkpoint()
        library_toolbar.addWidget(page.project_search)
        page.project_view_group = QButtonGroup(page)
        page.project_view_group.setExclusive(True)
        view_switcher = QFrame()
        yield from _gui_slice.checkpoint()
        view_switcher.setObjectName("projectViewSwitcher")
        view_switcher_layout = QHBoxLayout(view_switcher)
        view_switcher_layout.setContentsMargins(2, 2, 2, 2)
        view_switcher_layout.setSpacing(2)
        yield from _gui_slice.checkpoint()
        page.project_card_view_button = QToolButton()
        page.project_card_view_button.setObjectName("projectViewButton")
        # 五十二轮：视图切换图标走 themed role 注册（随主题重着色）。此前
        # _icon() 在创建时烘焙主题色、切主题不刷新——暗色 hub 下残留深色
        # 图标≈不可见（用户"卡片/列表切换图标几乎看不见"根因）。
        install_themed_icon(page.project_card_view_button, "fa5s.th-large")
        bind_text(page.project_card_view_button, '卡片视图', property='toolTip')
        yield from _gui_slice.checkpoint()
        page.project_card_view_button.setCheckable(True)
        page.project_card_view_button.clicked.connect(lambda: page._set_project_library_view("card"))
        page.project_view_group.addButton(page.project_card_view_button)
        view_switcher_layout.addWidget(page.project_card_view_button)
        yield from _gui_slice.checkpoint()
        page.project_list_view_button = QToolButton()
        page.project_list_view_button.setObjectName("projectViewButton")
        install_themed_icon(page.project_list_view_button, "fa5s.list")
        bind_text(page.project_list_view_button, '紧凑列表视图', property='toolTip')
        yield from _gui_slice.checkpoint()
        page.project_list_view_button.setCheckable(True)
        page.project_list_view_button.clicked.connect(lambda: page._set_project_library_view("list"))
        page.project_view_group.addButton(page.project_list_view_button)
        view_switcher_layout.addWidget(page.project_list_view_button)
        yield from _gui_slice.checkpoint()
        library_toolbar.addWidget(view_switcher)
        page.project_view_switcher = view_switcher
        page.project_manage_button = QPushButton("管理")
        page.project_manage_button.setObjectName("hubToolbarButton")
        yield from _gui_slice.checkpoint()
        install_themed_icon(page.project_manage_button, "fa5s.tasks")
        page.project_manage_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.project_manage_button.setMinimumHeight(40)
        page.project_manage_button.setCheckable(True)
        yield from _gui_slice.checkpoint()
        bind_text(page.project_manage_button, '批量选择工程，可一键清理空工程', property='toolTip')
        page.project_manage_button.clicked.connect(
            lambda checked=False: page._set_library_manage_mode(bool(checked))
        )
        library_toolbar.addWidget(page.project_manage_button)
        library_layout.addLayout(library_toolbar)
        yield from _gui_slice.checkpoint()

        # Batch-manage bar: visible only in selection mode. Selection is keyed
        # by resolved project path so sort/search stays live while managing.
        page.project_manage_bar = QFrame()
        page.project_manage_bar.setObjectName("libraryManageBar")
        manage_bar_layout = QHBoxLayout(page.project_manage_bar)
        manage_bar_layout.setContentsMargins(16, 10, 16, 10)
        yield from _gui_slice.checkpoint()
        manage_bar_layout.setSpacing(8)
        page.project_manage_count_label = QLabel("已选 0 项")
        page.project_manage_count_label.setObjectName("libraryManageCount")
        manage_bar_layout.addWidget(page.project_manage_count_label)
        yield from _gui_slice.checkpoint()
        manage_bar_layout.addStretch(1)
        page.project_select_empty_button = QPushButton("选中空工程")
        page.project_select_empty_button.setObjectName("libraryManageAction")
        bind_text(page.project_select_empty_button, '选中 0 条字幕且无源媒体的工程', property='toolTip')
        yield from _gui_slice.checkpoint()
        page.project_select_empty_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.project_select_empty_button.clicked.connect(lambda: page._library_select_empty_projects())
        manage_bar_layout.addWidget(page.project_select_empty_button)
        page.project_select_all_button = QPushButton("全选")
        yield from _gui_slice.checkpoint()
        page.project_select_all_button.setObjectName("libraryManageAction")
        page.project_select_all_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.project_select_all_button.clicked.connect(lambda: page._library_select_displayed(select_all=True))
        manage_bar_layout.addWidget(page.project_select_all_button)
        yield from _gui_slice.checkpoint()
        page.project_delete_button = QPushButton("删除所选")
        page.project_delete_button.setObjectName("libraryManageDanger")
        install_themed_icon(page.project_delete_button, "fa5s.trash-alt")
        page.project_delete_button.setCursor(Qt.CursorShape.PointingHandCursor)
        yield from _gui_slice.checkpoint()
        page.project_delete_button.setEnabled(False)
        page.project_delete_button.clicked.connect(lambda: page._delete_selected_library_projects())
        manage_bar_layout.addWidget(page.project_delete_button)
        page.project_manage_exit_button = QPushButton("完成")
        yield from _gui_slice.checkpoint()
        page.project_manage_exit_button.setObjectName("libraryManageAction")
        page.project_manage_exit_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.project_manage_exit_button.clicked.connect(lambda: page._set_library_manage_mode(False))
        manage_bar_layout.addWidget(page.project_manage_exit_button)
        yield from _gui_slice.checkpoint()
        page._library_manage_esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), page.project_manage_bar)
        page._library_manage_esc_shortcut.activated.connect(lambda: page._set_library_manage_mode(False))
        page.project_manage_bar.hide()
        library_layout.addWidget(page.project_manage_bar)
        yield from _gui_slice.checkpoint()

        yield '工程库导航'
        page.all_projects_stack = QStackedWidget()
        page.all_projects_stack.setObjectName("projectLibraryViewStack")
        page.all_projects_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        yield from _gui_slice.checkpoint()
        page.all_projects_stack.setMinimumHeight(360)
        page.all_projects_host = QWidget()
        page.all_projects_host.setObjectName("projectGridHost")
        page.all_projects_layout = QGridLayout(page.all_projects_host)
        yield from _gui_slice.checkpoint()
        page.all_projects_layout.setContentsMargins(0, 0, 0, 0)
        page.all_projects_layout.setHorizontalSpacing(24)
        page.all_projects_layout.setVerticalSpacing(16)
        page.all_projects_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        yield from _gui_slice.checkpoint()
        page.all_projects_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        page.all_projects_stack.addWidget(page.all_projects_host)
        page.project_list_host = QWidget()
        page.project_list_host.setObjectName("projectListHost")
        yield from _gui_slice.checkpoint()
        page.project_list_layout = QVBoxLayout(page.project_list_host)
        page.project_list_layout.setContentsMargins(0, 0, 0, 0)
        page.project_list_layout.setSpacing(8)
        page.project_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        yield from _gui_slice.checkpoint()
        page.all_projects_stack.addWidget(page.project_list_host)
        page.all_projects_stack.setCurrentIndex(0)
        page.project_card_view_button.setChecked(True)
        library_layout.addWidget(page.all_projects_stack)
        yield from _gui_slice.checkpoint()
        page.project_library_empty = QLabel("没有找到匹配的工程")
        page.project_library_empty.setObjectName("projectLibrarySubtitle")
        page.project_library_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page.project_library_empty.hide()
        yield from _gui_slice.checkpoint()
        library_layout.addWidget(page.project_library_empty)
        page.hub_loading_label = QLabel()
        page.hub_loading_label.setObjectName("projectLibrarySubtitle")
        page.hub_loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        yield from _gui_slice.checkpoint()
        page.hub_loading_label.hide()
        library_layout.addWidget(page.hub_loading_label)
        library_layout.addStretch(1)
        workspace_layers.addWidget(page.studio_empty)
        yield from _gui_slice.checkpoint()
        workspace_layers.setCurrentWidget(page.studio_empty)
        page._hub_ui_ready = True
        page.project_library_scroll.viewport().installEventFilter(page)
        page.studio_empty.show()
        yield from _gui_slice.checkpoint()
        page.studio_empty.raise_()
        QTimer.singleShot(0, page._refresh_studio_empty_state)
        for field, visible in page._editor_field_visibility.items():
            page._set_editor_field_visible(field, visible)
        QTimer.singleShot(0, page._update_editor_compactness)
        yield from _gui_slice.checkpoint()
        QTimer.singleShot(0, page._update_cue_table_layout)
        from ..design.presentation import prepare_controls, field_width
        prepare_controls(page)
        for editor in (page.project_search,):
            field_width(editor, 'preferred', size='compact')
        yield from _gui_slice.checkpoint()
        QTimer.singleShot(0, page._update_context_tab_labels)

        # First-show style work is part of the cooperative preparation too.
        if page.parentWidget() is not None:
            page.resize(page.parentWidget().size())
        from ..design.theme_scopes import prepare_steps
        from ..i18n_widgets import install_language_events
        from ..i18n import current_language
        language = getattr(page.window(), "_ui_language", None) or current_language()
        install_language_events()
        destination = getattr(page, "_initial_workspace_destination", None) or "library"
        deferred_layout = {"editor": page.studio_empty, "library": page.workspace_splitter}.get(destination)
        yield from prepare_steps(page, language=language, deferred_layout=deferred_layout)
        page.setProperty("_2b_language_applied", language)

    def _cue_list_panel(self) -> QFrame:
        from ..design.gui_slices import finish
        return finish(self._cue_list_panel_steps())

    def _cue_list_panel_steps(self):
        from ..design.gui_slices import GuiSlice
        budget = GuiSlice()
        page = self.page
        CueBadgeDelegate = self._cue_badge_delegate_type
        CueIndexDelegate = self._cue_index_delegate_type
        CueTableModel = self._cue_table_model_type
        panel = QFrame()
        panel.setObjectName("cueListPanel")
        # 1920px at 175% DPI is only ~1097 logical px. Keep all three major
        # regions visible while retaining the normal 380px list width at 100%.
        panel.setMinimumWidth(280)
        # 2026-10-22 (user, 1080p at 125%): the list's controls need 329 px,
        # which pinned the workspace divider. A short panel scrolls instead.
        frame_layout = QVBoxLayout(panel)
        frame_layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(panel)
        scroll.setObjectName("cueListScroll")
        scroll.viewport().setObjectName("cueListViewport")
        scroll.setStyleSheet("QScrollArea#cueListScroll, QWidget#cueListViewport, "
                             "QWidget#cueListContent { background: transparent; }")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        content = QWidget()
        content.setObjectName("cueListContent")
        # Width follows the panel (rows squeeze as before); only height scrolls.
        content.setMinimumWidth(0)
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        scroll.setWidget(content)
        # 2026-10-25: a double-clicked media-pool source previews in this slot
        # (studio_source_monitor, page 1, built on first use).
        page.cue_list_stack = QStackedWidget(panel)
        page.cue_list_stack.setObjectName("cueListStack")
        page.cue_list_stack.addWidget(scroll)
        frame_layout.addWidget(page.cue_list_stack)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 9, 8, 8)
        layout.setSpacing(7)
        title = QLabel("字幕列表")
        title.setObjectName("sectionTitle")
        title_row = QHBoxLayout()
        title_row.addWidget(title, 1)
        # 2026-11-09 (user, redesign review): AI 校对 and AI 清理 were two
        # loud buttons in the title row; they now live in one「AI」menu.
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QToolButton
        from ..design.studio_theme import create_studio_menu
        from .studio_widgets import _icon
        # 2026-11-10 (user): every AI command lives in this one menu — 校对 /
        # 清理 / 断句 / 翻译 for the project, 优化 / 修轴 / 重识别 / 翻译 for
        # the current or selected subtitles — instead of four places.
        page.cue_ai_button = QToolButton()
        page.cue_ai_button.setObjectName("cueAiButton")
        page.cue_ai_button.setText("AI 工具")
        bind_text(page.cue_ai_button, 'AI 工具')
        bind_text(page.cue_ai_button, '打开左侧 AI 页：校对、清理、断句、翻译、修轴、重新识别', property='toolTip')
        install_themed_icon(page.cue_ai_button, "fa5s.magic", "accent")
        page.cue_ai_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        page.cue_ai_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.cue_ai_button.setIconSize(QSize(15, 15))
        # 2026-12-03 (user: the long menu was too crowded): the button opens the left AI
        # page. The old menu is still built, unattached, so its actions keep their names
        # for automation; nothing shows it.
        ai_menu = create_studio_menu(page.cue_ai_button, theme_on_show=True)
        ai_menu.setObjectName("cueAiMenu")
        from .studio_ai_menu import build_ai_menu
        build_ai_menu(page, ai_menu)
        page.cue_ai_menu = ai_menu
        from .ai_actions_page import show_ai_actions_page
        page.cue_ai_button.clicked.connect(lambda _checked=False: show_ai_actions_page(page))
        title_row.addWidget(page.cue_ai_button)
        layout.addLayout(title_row)
        # Task progress and failures belong to the existing task panel. Do not
        # create a recognition/recovery status row above the caption filters.
        # 2026-11-09 (redesign): the three filters share one row; review
        # controls (连续审核 / 开始审核) take the row below.
        # 2026-11-11 (user's design A): one segmented track instead of three
        # separate white chips. 2026-11-12: 开始审核 sits at the end of the
        # search row and 连续审核 at the left of the footer, as drawn.
        page.cue_filter_track = QFrame()
        page.cue_filter_track.setObjectName("cueFilterTrack")
        filters = QHBoxLayout(page.cue_filter_track)
        filters.setContentsMargins(3, 3, 3, 3)
        filters.setSpacing(3)
        page.cue_filter_group = QButtonGroup(page)
        page.cue_filter_group.setExclusive(True)
        page.cue_filter_buttons: dict[str, QPushButton] = {}
        for index, (key, caption) in enumerate(
            (("all", "全部"), ("priority", "建议确认"), ("critical", "需要检查"))
        ):
            button = CountChip(caption, key)
            button.setObjectName("filterChip")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, value=key: page._set_cue_filter(value))
            page.cue_filter_group.addButton(button)
            page.cue_filter_buttons[key] = button
            button.setMinimumWidth(0)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            filters.addWidget(button, 1)
        page.cue_filter_buttons["all"].setChecked(True)
        layout.addWidget(page.cue_filter_track)
        page.continuous_review_toggle = QCheckBox("连续审核")
        bind_text(page.continuous_review_toggle, '播放当前审核字幕前后语境，并在片段结束后暂停', property='toolTip')
        page.continuous_review_toggle.toggled.connect(page._set_continuous_review)
        page.review_entry_button = QPushButton("▶ 开始审核")
        page.review_entry_button.setObjectName("reviewEntryButton")
        # Its label shortens on a narrow list; the text pass must not pin the long width.
        page.review_entry_button.setProperty("flexibleWidth", True)
        bind_text(page.review_entry_button, '进入优先审核；快捷键 R', property='toolTip')
        page.review_entry_button.clicked.connect(lambda: page._set_review_mode(not page._review_mode))
        layout.addWidget(self._bulk_review_strip())
        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        yield from budget.checkpoint()
        page.cue_search = QLineEdit()
        page.cue_search.setObjectName("cueSearch")
        bind_text(page.cue_search, '搜索文本、说话人...', property='placeholderText')
        page.cue_search.setClearButtonEnabled(True)
        from ..design.themed_icons import colored_icon as _colored_icon
        from ..design.theme_manager import theme_key as _theme_key
        from ..design.ui_theme import theme_definition as _theme_definition
        page.cue_search.addAction(_colored_icon("fa5s.search", _theme_definition(_theme_key()).text_muted),
                                  QLineEdit.ActionPosition.LeadingPosition)
        page.cue_search.textChanged.connect(lambda value: page.cue_model.set_query(value))
        search_row.addWidget(page.cue_search, 1)
        filter_button = page._tool_button("fa5s.filter", "筛选当前字幕列表", page._show_filter_menu)
        page.cue_filter_button = filter_button
        search_row.addWidget(filter_button)
        page.cue_view_button = page._tool_button("fa5s.table", "表格视图 · 关闭后按双行阅读显示（时间、说话人、状态在上，句子在下）",
                                                  lambda: None)
        page.cue_view_button.setCheckable(True)
        # 2026-11-12 (user, design A): the search box takes the row's width;
        # the table/reading toggle sits beside 「AI 工具」 in the title row.
        title_row.insertWidget(1, page.cue_view_button)
        filter_button.setObjectName("cueFilterButton")
        filter_button.setIconSize(QSize(14, 14))  # 2026-11-12 (user): the 24 px funnel was too big
        search_row.addWidget(page.review_entry_button)
        layout.addLayout(search_row)
        # 2026-12-03: the loudness meter toggle joins this row
        # (live_audio_meter.install_cue_list_meter).
        page.cue_search_row = search_row
        from .studio_bilingual import build_cue_layer_switcher, sync_cue_list_layer_controls
        layout.addWidget(build_cue_layer_switcher(page))

        yield from budget.checkpoint()
        page.cue_table = ResponsiveCueTableView()
        page.cue_table.setObjectName("cueTable")
        page.cue_model = CueTableModel(parent=page.cue_table)
        page.cue_table.setModel(page.cue_model)
        page.cue_model.text_layer_changed.connect(lambda _layer: sync_cue_list_layer_controls(page))
        page.cue_model.text_edit_requested.connect(
            lambda cue_id, text: page._timeline_text_edited(cue_id, False, text)
        )
        page.cue_model.translation_edit_requested.connect(
            lambda cue_id, text: page._timeline_text_edited(cue_id, True, text)
        )
        page.cue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        page.cue_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        page.cue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        page.cue_table.setTabKeyNavigation(True)
        page.cue_table.setAlternatingRowColors(True)
        page.cue_table.setShowGrid(False)
        # 2026-11-12 (user): the rows take the whole width and the wheel
        # scrolls them; no visible scroll bar beside the cards.
        page.cue_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        page.cue_table.setFrameShape(QFrame.Shape.NoFrame)
        page.cue_table.verticalHeader().hide()
        page.cue_table.verticalHeader().setDefaultSectionSize(42)
        page.cue_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        badge_delegate = CueBadgeDelegate(page.cue_table)
        page.cue_table.setItemDelegateForColumn(2, badge_delegate)
        page.cue_table.setItemDelegateForColumn(4, badge_delegate)
        page.cue_table.setItemDelegateForColumn(0, CueIndexDelegate(page.cue_table))
        page.cue_table.clicked.connect(page._table_activated)
        page.cue_table.selectionModel().selectionChanged.connect(
            page._cue_table_selection_changed
        )
        page.cue_table.clicked.connect(page._cue_table_clicked)
        page.cue_table.selectionModel().currentChanged.connect(
            page._cue_table_current_changed
        )
        page.cue_table.first_selected_rows_painted.connect(
            page._selection_first_visual
        )
        page.cue_table.doubleClicked.connect(page._begin_list_inline_edit)
        page.cue_table.enter_edit_requested.connect(page._begin_list_enter_edit)
        from .studio_translation_edit import show_cue_list_context_menu
        page.cue_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        page.cue_table.customContextMenuRequested.connect(lambda pos: show_cue_list_context_menu(page, pos))
        header = page.cue_table.horizontalHeader()
        for column, width in ((0, 36), (1, 88), (2, 66), (4, 58)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            page.cue_table.setColumnWidth(column, width)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        from .studio_cue_table import CueReadingDelegate
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QStyledItemDelegate
        yield from budget.checkpoint()
        page.cue_reading_delegate = CueReadingDelegate(page.cue_table)
        page.cue_reading_delegate.review_confirm_requested.connect(page._confirm_review_cue)
        page.cue_reading_delegate.retranslate_requested.connect(page._retranslate_single_cue)
        page.cue_reading_delegate.rough_cut_toggle_requested.connect(page._toggle_rough_cut_cue)
        page._cue_text_delegate = QStyledItemDelegate(page.cue_table)

        def set_cue_list_view(mode: str, *, remember: bool = True) -> None:
            reading = mode != "table"
            table = page.cue_table
            table.reading = reading
            table.setItemDelegateForColumn(3, page.cue_reading_delegate if reading else page._cue_text_delegate)
            table.horizontalHeader().setVisible(not reading)
            table.setAlternatingRowColors(not reading)
            table.setWordWrap(False)
            table.verticalHeader().setDefaultSectionSize(
                CueReadingDelegate.row_height(table.font(), bilingual=page.cue_model.bilingual_cards) if reading else 42)
            table.setProperty("cueView", "reading" if reading else "table")
            table.style().unpolish(table)
            table.style().polish(table)
            table.apply_responsive_layout()
            button = page.cue_view_button
            button.blockSignals(True)
            button.setChecked(not reading)
            button.blockSignals(False)
            if remember:
                QSettings("2ByteASR", "2ByteASR").setValue("studio/cue_list_view", "reading" if reading else "table")
            table.viewport().update()

        page._set_cue_list_view = set_cue_list_view
        page.cue_view_button.toggled.connect(lambda checked: set_cue_list_view("table" if checked else "reading"))
        set_cue_list_view(str(QSettings("2ByteASR", "2ByteASR").value("studio/cue_list_view", "reading") or "reading"),
                          remember=False)
        page.cue_table.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        # 2026-12-03 (user, 合并版 ③): the rows share their line with a slim,
        # hideable loudness strip (live_audio_meter.install_cue_list_meter).
        page.cue_table_row = QHBoxLayout()
        page.cue_table_row.setContentsMargins(0, 0, 0, 0)
        page.cue_table_row.setSpacing(4)
        page.cue_table_row.addWidget(page.cue_table, 1)
        layout.addLayout(page.cue_table_row, 1)
        yield from budget.checkpoint()
        page.cue_zero_state = QFrame()
        page.cue_zero_state.setObjectName("studioCueZeroState")
        zero_layout = QVBoxLayout(page.cue_zero_state)
        zero_layout.setContentsMargins(18, 24, 18, 24)
        zero_layout.setSpacing(9)
        zero_layout.addStretch(1)
        zero_title = QLabel("暂无字幕")
        zero_title.setObjectName("sectionTitle")
        zero_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        zero_layout.addWidget(zero_title)
        zero_note = QLabel("可使用当前识别方案生成字幕，或导入已有字幕文件。")
        page.cue_zero_note = zero_note
        zero_note.setObjectName("studioSaveState")
        zero_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        zero_note.setWordWrap(True)
        zero_layout.addWidget(zero_note)
        page.cue_recognize_button = QPushButton("识别字幕")
        page.cue_recognize_button.setObjectName("studioPrimary")
        page.cue_recognize_button.setCursor(Qt.CursorShape.PointingHandCursor)
        # clicked(bool) is a checked state, not a recognition time range.
        page.cue_recognize_button.clicked.connect(lambda _checked=False: page._open_recognition_sheet())
        zero_layout.addWidget(page.cue_recognize_button)
        # 四十三轮：识别期间"暂无字幕"区显示运行状态（用户点名——顶部芯片
        # 太难看到）。含取消与"查看详细进度"（跳主页进度页，可返回 Studio）。
        page.recognition_zero_card = QFrame()
        page.recognition_zero_card.setObjectName("contextCard")
        zero_recognition_layout = QVBoxLayout(page.recognition_zero_card)
        zero_recognition_layout.setContentsMargins(12, 10, 12, 10)
        zero_recognition_layout.setSpacing(7)
        page.recognition_zero_label = QLabel("识别中")
        page.recognition_zero_label.setObjectName("studioSaveState")
        page.recognition_zero_label.setWordWrap(True)
        zero_recognition_layout.addWidget(page.recognition_zero_label)
        zero_recognition_row = QHBoxLayout()
        page.recognition_zero_cancel = QPushButton("取消识别")
        page.recognition_zero_cancel.setObjectName("studioButton")
        page.recognition_zero_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(page.recognition_zero_cancel, '安全取消当前识别任务（在阶段边界退出）', property='toolTip')
        page.recognition_zero_cancel.clicked.connect(page.recognition_cancel_requested.emit)
        zero_recognition_row.addWidget(page.recognition_zero_cancel)
        page.recognition_zero_detail = QPushButton("查看详细进度")
        page.recognition_zero_detail.setObjectName("studioButton")
        page.recognition_zero_detail.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(page.recognition_zero_detail, '跳转到主页的识别进度页查看阶段与日志，可返回 Studio', property='toolTip')
        page.recognition_zero_detail.clicked.connect(page.recognition_detail_requested.emit)
        zero_recognition_row.addWidget(page.recognition_zero_detail)
        zero_recognition_layout.addLayout(zero_recognition_row)
        page.recognition_zero_card.hide()
        zero_layout.addWidget(page.recognition_zero_card)
        page.cue_import_subtitles_button = QPushButton("导入字幕或歌词")
        page.cue_import_subtitles_button.setObjectName("studioButton")
        page.cue_import_subtitles_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.cue_import_subtitles_button.clicked.connect(page._open_subtitle_import_dialog)
        zero_layout.addWidget(page.cue_import_subtitles_button)
        zero_layout.addStretch(1)
        page.cue_zero_state.hide()
        layout.addWidget(page.cue_zero_state, 1)
        page.cue_empty_state = QLabel("没有需要检查的字幕\n当前优先审核队列已处理完成。")
        page.cue_empty_state.setObjectName("studioEmptyHint")
        page.cue_empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page.cue_empty_state.setWordWrap(True)
        page.cue_empty_state.hide()
        layout.addWidget(page.cue_empty_state, 1)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        footer.addWidget(page.continuous_review_toggle)
        yield from budget.checkpoint()
        page.jump_spin = QSpinBox()
        page.jump_spin.setObjectName("cueStepPosition")
        page.jump_spin.setRange(1, 1)
        page.jump_spin.setFixedWidth(56)
        page.jump_spin.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        page.jump_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        bind_text(page.jump_spin, '跳转到第几条（输入后回车）', property='toolTip')
        bind_text(page.jump_spin, '跳转', property='accessibleName')
        # Only a number the user changed jumps; the box otherwise follows the
        # selection (_sync_jump_position sets it with signals blocked).
        page.jump_spin.valueChanged.connect(lambda _value: setattr(page, "_jump_pending", True))
        page.jump_spin.editingFinished.connect(page._jump_to_row)
        page.cue_total_label = QLabel("/ 0")
        page.cue_total_label.setObjectName("cueStepTotal")
        footer.addStretch(1)
        # 2026-11-11 (user's design A): 上一条 / 下一条 as one pill stepper.
        stepper = page.cue_stepper = QFrame()
        stepper.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        stepper.setObjectName("cueStepper")
        steps = QHBoxLayout(stepper)
        steps.setContentsMargins(3, 3, 3, 3)
        steps.setSpacing(3)
        for name, glyph, caption, delta in (("cueStepPrevious", "‹", "上一条", -1), ("cueStepNext", "›", "下一条", 1)):
            step = QPushButton(glyph)
            step.setObjectName(name)
            step.setCursor(Qt.CursorShape.PointingHandCursor)
            bind_text(step, caption, property='toolTip')
            bind_text(step, caption, property='accessibleName')
            step.clicked.connect(lambda _checked=False, value=delta: page._step_cue(value))
            steps.addWidget(step)
            setattr(page, "cue_step_previous" if delta < 0 else "cue_step_next", step)
            if delta < 0:
                # The position between the arrows: type a number to jump.
                steps.addWidget(page.jump_spin)
                steps.addWidget(page.cue_total_label)
                steps.addSpacing(4)
        footer.addWidget(stepper)
        more = page._tool_button("fa5s.ellipsis-h", "更多字幕列表操作", None)
        page.cue_list_more_button = more
        list_menu = create_studio_menu(more)
        set_click_menu(more, list_menu, lambda: page._fill_cue_list_menu(list_menu))
        footer.addWidget(more)
        layout.addLayout(footer)
        self._compact_review_labels(panel)
        return panel

    def _compact_review_labels(self, panel) -> None:
        """A narrow list shortens 开始审核 / 连续审核 so the search box and
        the stepper keep their room; the tooltips keep the full meaning."""
        page = self.page
        state = {"compact": None}

        def apply(width: int) -> None:
            compact = width < (352 if state["compact"] else 336)
            if compact == state["compact"]:
                return
            state["compact"] = compact
            bind_text(page.review_entry_button, "▶ 审核" if compact else "▶ 开始审核")
            bind_text(page.continuous_review_toggle, "连续" if compact else "连续审核")
            # The total is also in the 全部 filter; a narrow pill keeps only the position.
            page.cue_total_label.setVisible(not compact)

        class _Width(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Resize:
                    apply(watched.width())
                return False
        panel._compact_review_filter = _Width(panel)
        panel.installEventFilter(panel._compact_review_filter)
        apply(panel.width())

    def _bulk_review_strip(self) -> QWidget:
        """A one-line strip for 全部标记已检查, shown only while the button is
        enabled (2026-11-11, user's design A). The review code keeps driving
        ``page.confirm_all_reviews_button`` (text and enabled state); a page
        without ``_confirm_all_reviews`` never enables it, so the strip stays hidden."""
        from ..design.elided_label import ElidedLabel
        page = self.page
        strip = page.confirm_all_reviews_strip = QFrame()
        strip.setObjectName("bulkReviewStrip")
        row = QHBoxLayout(strip)
        row.setContentsMargins(12, 3, 3, 3)
        row.setSpacing(8)
        dot = QLabel()
        dot.setObjectName("bulkReviewDot")
        dot.setFixedSize(8, 8)
        row.addWidget(dot)
        note = page.confirm_all_reviews_note = ElidedLabel("", mode=Qt.TextElideMode.ElideRight, minimum=0)
        note.setObjectName("bulkReviewNote")
        bind_text(note, '保留当前字幕内容，确认本工程全部待检查项。', property='toolTip')
        row.addWidget(note, 1)
        button = page.confirm_all_reviews_button = QPushButton('全部标为已检查')
        button.setObjectName("bulkReviewButton")
        from ..design.themed_icons import colored_icon as _colored_icon
        from ..design.theme_manager import theme_key as _theme_key
        from ..design.ui_theme import theme_definition as _theme_definition
        button.setIcon(_colored_icon("fa5s.check-double", _theme_definition(_theme_key()).text_on_accent))
        button.setIconSize(QSize(12, 12))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setEnabled(False)
        bind_text(button, '保留当前字幕内容，确认本工程全部待检查项。', property='toolTip')
        handler = getattr(page, "_confirm_all_reviews", None)
        if handler is not None:
            button.clicked.connect(handler)
        row.addWidget(button)

        class _FollowEnabled(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.EnabledChange:
                    strip.setVisible(watched.isEnabled())
                return False
        strip._follow_enabled = _FollowEnabled(strip)
        button.installEventFilter(strip._follow_enabled)
        strip.setVisible(False)
        return strip

    def _video_transform_panel(self) -> QWidget:
        from ..design.gui_slices import finish
        return finish(self._video_transform_panel_steps())

    def _video_transform_panel_steps(self, panel=None):
        from ..design.gui_slices import GuiSlice, GUI_YIELD
        _gui_slice = GuiSlice()
        page = self.page
        if panel is None:
            panel = QWidget()
            panel.setObjectName("videoInspector")
            QVBoxLayout(panel)
        layout = panel.layout()
        yield from _gui_slice.checkpoint()
        layout.setContentsMargins(14, 6, 14, 16)
        layout.setSpacing(10)
        # 2026-10-23 (user's design C): the selected clip as a tinted chip, then
        # fold cards that show a one-line summary (运动 open, the rest folded),
        # a small canvas picture to drag the clip's position, soft fields.
        from ..design.soft_widgets import FoldCard, SegmentedControl, UnitField, WrapLayout, flexible_combo
        from .video_inspector_widgets import SliderValueRow, VideoPositionPad
        yield from _gui_slice.checkpoint()
        chip = QFrame()
        chip.setObjectName("videoClipChip")
        chip_row = QHBoxLayout(chip)
        chip_row.setContentsMargins(10, 8, 12, 8)
        yield from _gui_slice.checkpoint()
        chip_row.setSpacing(10)
        chip_icon = QLabel()
        chip_icon.setObjectName("videoClipIcon")
        chip_icon.setFixedSize(30, 30)
        yield from _gui_slice.checkpoint()
        chip_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chip_icon.setPixmap(self._icon("fa5s.film", "#ffffff").pixmap(15, 15))
        chip_row.addWidget(chip_icon)
        page.video_clip_icon = chip_icon
        yield from _gui_slice.checkpoint()
        page.video_transform_selection_label = QLabel("在时间线选择视频片段或字幕")
        page.video_transform_selection_label.setObjectName("videoSelectionSummary")
        page.video_transform_selection_label.setWordWrap(True)
        chip_row.addWidget(page.video_transform_selection_label, 1)
        yield from _gui_slice.checkpoint()
        layout.addWidget(chip)
        # 2026-10-24 (user): captions move here too. A selected caption shows
        # its 位置与变换 card in place of the clip cards (the two selections
        # exclude each other); _sync_video_tab_selection picks the side.
        from ..caption_style.caption_transform_panel import CaptionTransformPanel
        page.caption_transform_panel = CaptionTransformPanel(page)
        page.caption_transform_panel.hide()
        yield from _gui_slice.checkpoint()
        layout.addWidget(page.caption_transform_panel)
        clip_host = QWidget()
        clip_host.setObjectName("videoClipControls")
        page.video_clip_controls = clip_host
        yield from _gui_slice.checkpoint()
        clip_layout = QVBoxLayout(clip_host)
        clip_layout.setContentsMargins(0, 0, 0, 0)
        clip_layout.setSpacing(10)
        layout.addWidget(clip_host)
        yield from _gui_slice.checkpoint()
        # A locked track says so under the clip name, with the way out beside it.
        # Both start hidden; an empty row takes no room.
        page.video_lock_notice = QLabel('轨道已锁定，位置与外观暂不可编辑。')
        page.video_lock_notice.setWordWrap(True)
        page.video_lock_notice.setObjectName('softMeta')
        page.video_unlock_button = QPushButton('解锁轨道')
        yield from _gui_slice.checkpoint()
        page.video_unlock_button.setObjectName('studioButton')
        page.video_unlock_button.setProperty('softRole', 'tint')
        page.video_unlock_button.setProperty('softSize', 'sm')
        page.video_unlock_button.setProperty('flexibleWidth', True)
        yield from _gui_slice.checkpoint()
        page.video_unlock_button.clicked.connect(page._unlock_selected_video_track)
        page.video_lock_notice.hide()
        page.video_unlock_button.hide()
        lock_row = QHBoxLayout()
        yield from _gui_slice.checkpoint()
        lock_row.setSpacing(8)
        lock_row.addWidget(page.video_lock_notice, 1)
        lock_row.addWidget(page.video_unlock_button, 0, Qt.AlignmentFlag.AlignVCenter)
        clip_layout.addLayout(lock_row)
        yield from _gui_slice.checkpoint()
        from .studio_transition_ui import create_inspector
        create_inspector(page,clip_layout)

        def spin(name: str, minimum: float, maximum: float, suffix: str = "") -> ScrubDoubleSpinBox:
            # ADR-0005（四十五轮）：数值行支持按住左右拖拽调值（Premiere 逻辑）。
            control = ScrubDoubleSpinBox()
            control.setObjectName(name)
            control.setRange(minimum, maximum)
            control.setDecimals(2)
            control.setSingleStep(1.0)
            control.setSuffix(suffix)
            control.valueChanged.connect(page._video_transform_control_preview)
            control.editingFinished.connect(page._video_transform_control_committed)
            control.scrubFinished.connect(page._video_transform_control_committed)
            return control

        controls = (
            ("位置 X", "video_position_x", -400.0, 500.0, "%"),
            ("位置 Y", "video_position_y", -400.0, 500.0, "%"),
            ("缩放 X", "video_scale_x", 1.0, 2000.0, "%"),
            ("缩放 Y", "video_scale_y", 1.0, 2000.0, "%"),
            ("旋转", "video_rotation", -360.0, 360.0, "°"),
            ("不透明度", "video_opacity", 0.0, 100.0, "%"),
            ("锚点 X", "video_anchor_x", 0.0, 100.0, "%"),
            ("锚点 Y", "video_anchor_y", 0.0, 100.0, "%"),
        )
        yield from _gui_slice.checkpoint()
        page.video_transform_controls = []
        for index in (0, 1, 2, 3, 4):
            _label, name, minimum, maximum, suffix = controls[index]
            control = spin(name, minimum, maximum, suffix)
            setattr(page, name, control)
            page.video_transform_controls.append(control)
        # 2026-12-09 (A3): 锚点 X / Y are a row of the card (percent of the picture, as the 3×3 grid
        # wrote them). A change moves the anchor and keeps the picture still, like the grid did:
        # nothing is previewed while dragging (the picture would not move) and the release or Enter
        # is one undo step through apply_anchor.
        from .video_motion_list import TrimmedSpin

        def commit_anchor(*_args):
            if getattr(page, "_updating_video_transform_ui", False):
                return
            track, clip = page._selected_video_clip()
            if track is None or clip is None:
                return
            wanted = (page.video_anchor_x.value() / 100., page.video_anchor_y.value() / 100.)
            stored = (float(clip.transform.anchor_x), float(clip.transform.anchor_y))
            if all(abs(a - b) <= 0.000051 for a, b in zip(wanted, stored)):
                return                         # focus left without an edit (two decimals shown)
            from .anchor_compensation import apply_anchor
            if not apply_anchor(page, *wanted):
                from .video_property_keys import shown_transform
                page._set_video_transform_controls(shown_transform(page, clip))
        for index in (6, 7):
            _label, name, minimum, maximum, _suffix = controls[index]
            control = TrimmedSpin()
            control.setObjectName(name)
            control.setRange(minimum, maximum)
            control.setDecimals(2)
            control.setSingleStep(1.0)
            control.editingFinished.connect(commit_anchor)
            control.scrubFinished.connect(commit_anchor)
            setattr(page, name, control)
            page.video_transform_controls.append(control)

        def field_row(title, *widgets):
            row = QHBoxLayout()
            row.setSpacing(6)
            label = QLabel(title)
            label.setObjectName("softLabel")
            row.addWidget(label)
            for widget, stretch in widgets:
                row.addWidget(widget, stretch)
            return row

        # 2026-12-05 (user, draft version 4): no small preview picture and no value shown twice.
        # 位置 / 缩放 / 锚点 / 旋转 / 不透明度 are one list with their keyframes (video_motion_list,
        # draft A3 since 2026-12-09) and the Motion-style easing editor below it; 适配 moved to the
        # canvas's right-click.
        # 2026-12-10 (user): 重置 became 恢复默认值 — it used to key the defaults at the playhead
        # when a value had keys, so the animation stayed; now the keys of these values go too.
        page.video_transform_reset = QPushButton('恢复默认值')
        page.video_transform_reset.setObjectName('studioButton')
        page.video_transform_reset.setProperty('softRole', 'ghost')
        page.video_transform_reset.setProperty('softSize', 'sm')
        page.video_transform_reset.setProperty('flexibleWidth', True)
        bind_text(page.video_transform_reset,
                  '位置居中、缩放 100%、方向和旋转 0°、锚点居中、不透明度 100%、混合模式正常，并清除这些值的关键帧（一步撤销）',
                  property='toolTip')

        def reset_transform():
            from .video_property_keys import restore_defaults
            restore_defaults(page)
        page.video_transform_reset.clicked.connect(reset_transform)
        motion_card = FoldCard("变换", expanded=True, trailing=page.video_transform_reset)
        yield from _gui_slice.checkpoint()
        motion_card.setProperty("summaryWhenOpen", True)
        motion_card.set_expanded(True, notify=False)
        page.video_motion_card = motion_card
        body = motion_card.body_layout
        body.setSpacing(8)
        yield from _gui_slice.checkpoint()
        # 五十轮（用户反馈）：缩放默认等比（链锁 ON），改 X 自动带 Y；按钮可关闭。
        page.video_scale_link = QToolButton()
        page.video_scale_link.setObjectName("videoScaleLink")
        page.video_scale_link.setCheckable(True)
        page.video_scale_link.setChecked(True)
        page.video_scale_link.setFixedSize(22, 22)
        page.video_scale_link.setAutoRaise(True)
        yield from _gui_slice.checkpoint()
        bind_text(page.video_scale_link, '等比缩放：开着时改 X 或 Y 另一个跟着变，主画面拖角也保持比例（按住 Shift 反过来）',
                  property='toolTip')
        install_themed_icon(page.video_scale_link, "fa5s.link", "accent")

        def _scale_link_toggled(checked: bool) -> None:
            install_themed_icon(page.video_scale_link, "fa5s.link" if checked else "fa5s.unlink",
                                "accent" if checked else "secondary")

        page.video_scale_link.toggled.connect(_scale_link_toggled)
        yield from _gui_slice.checkpoint()
        # The position reads as canvas pixels (960 540); the percent boxes stay as the values the rest
        # of Studio reads, hidden.
        from .video_property_keys import PixelPosition, PropertyKeys
        for hidden in (page.video_position_x, page.video_position_y):
            hidden.setParent(motion_card)
            hidden.hide()

        def pixel_spin(name):
            control = ScrubDoubleSpinBox()
            control.setObjectName(name)
            return control
        page.video_pixel_position = PixelPosition(page, page.video_position_x, page.video_position_y, pixel_spin)
        pixel_x, pixel_y = page.video_pixel_position.pixels
        page.video_property_keys = {
            'position': PropertyKeys(page, ('position_x', 'position_y'), '位置'),
            'scale': PropertyKeys(page, ('scale_x', 'scale_y'), '缩放'),
            'rotation': PropertyKeys(page, ('rotation',), '旋转'),
            'opacity': PropertyKeys(page, ('opacity',), '不透明度'),
        }
        yield from _gui_slice.checkpoint()
        page.video_opacity = spin('video_opacity', 0., 100., '%')
        page.video_transform_controls.append(page.video_opacity)
        page._video_slider_rows = []
        page.video_blend_mode = QComboBox(motion_card)
        from ..playback.blend_modes import LABELS as blend_labels, MODES as blend_values
        for blend_value in blend_values:        # 2026-12-10: the full Photoshop / After Effects set, in groups
            page.video_blend_mode.addItem(blend_labels[blend_value], blend_value)
        page.video_blend_mode.activated.connect(page._video_effects_control_committed)
        page.video_blend_mode.hide()
        yield from _gui_slice.checkpoint()
        from .video_motion_list import EaseEditor, MotionList, blend_chip, style_number
        page.video_motion_list = MotionList(page)
        for name, boxes in (('position', (pixel_x, pixel_y)), ('scale', (page.video_scale_x, page.video_scale_y)),
                            ('anchor', (page.video_anchor_x, page.video_anchor_y)),
                            ('rotation', (page.video_rotation,)), ('opacity', (page.video_opacity,))):
            for box in boxes:
                style_number(box, name)
        for box, suffix in ((pixel_x, ''), (pixel_y, ''), (page.video_scale_x, ''), (page.video_scale_y, ''),
                            (page.video_anchor_x, ''), (page.video_anchor_y, '')):
            box.setSuffix(suffix)
        page.video_scale_x.setDecimals(1)
        page.video_scale_y.setDecimals(1)
        page.video_rotation.setDecimals(1)
        page.video_opacity.setDecimals(0)
        page.video_blend_chip = blend_chip(page)
        page.video_motion_list.add_row('position', '位置', (pixel_x, pixel_y), page.video_property_keys['position'])
        page.video_motion_list.add_row('scale', '缩放', (page.video_scale_x, page.video_scale_y, page.video_scale_link),
                                       page.video_property_keys['scale'])
        page.video_motion_list.add_anchor_row((page.video_anchor_x, page.video_anchor_y))
        page.video_motion_list.add_row('rotation', '旋转', (page.video_rotation,), page.video_property_keys['rotation'])
        page.video_motion_list.add_row('opacity', '不透明度', (page.video_opacity, page.video_blend_chip),
                                       page.video_property_keys['opacity'])
        body.addWidget(page.video_motion_list)
        yield from _gui_slice.checkpoint()
        page.video_ease_editor = EaseEditor(page, page.video_motion_list)
        body.addWidget(page.video_ease_editor)
        from .space_rows import install as install_space_rows
        install_space_rows(page, motion_card)       # the 3D switch and 位置 Z / 方向 / X 旋转 / Y 旋转
        yield from _gui_slice.checkpoint()
        # No more stacking of X under Y (fields shrink with the drawer).
        page._video_axis_pairs = []
        # 适配 stays as a hidden combo: the canvas's right-click menu drives it.
        page.video_fit_mode = QComboBox(panel)
        page.video_fit_mode.addItem("完整显示", "contain")
        page.video_fit_mode.addItem("填满画布", "cover")
        page.video_fit_mode.addItem("拉伸", "stretch")
        page.video_fit_mode.activated.connect(page._video_fit_mode_committed)
        page.video_fit_mode.hide()
        clip_layout.addWidget(motion_card)
        yield from _gui_slice.checkpoint()
        # 2026-12-09: 裁剪 for a picture, 调整图层 for an adjustment layer; only one of them shows.
        from .layer_cards import LayerCards
        page.layer_cards = LayerCards(page, clip_layout)
        # 2026-12-10 (motion workbench M1): 形状 for a shape layer, with the pen on the picture.
        from .shape_card import ShapeCard
        page.shape_card = ShapeCard(page, clip_layout)
        yield from _gui_slice.checkpoint()
        # 2026-12-11 (motion workbench M2): 文字 for a text layer, typed on the picture itself.
        from .text_card import TextCard
        page.text_card = TextCard(page)
        for _part in page.text_card.build(clip_layout):
            yield from _gui_slice.checkpoint()
        # 2026-12-11 (motion workbench M3): 画笔 for a paint layer, drawn on the picture with a pen or the mouse.
        from .paint_card import PaintCard
        page.paint_card = PaintCard(page)
        for _part in page.paint_card.build(clip_layout):
            yield from _gui_slice.checkpoint()
        # 木偶 for a clip with a puppet: an empty hidden widget until one is chosen.
        from .puppet_card import PuppetCard
        page.puppet_card = PuppetCard(page)
        for _part in page.puppet_card.build(clip_layout):
            yield from _gui_slice.checkpoint()
        # 2026-12-11 (motion workbench M4): 遮罩, another layer cutting this one out.
        from .matte_card import MatteCard
        page.matte_card = MatteCard(page, clip_layout)
        yield from _gui_slice.checkpoint()
        # Both selection types share one parent control, after the active transform.
        from .parenting_ui import ParentCard
        page.parent_card = ParentCard(page, layout, layout.count())
        from .camera_card import CameraCard
        page.camera_card = CameraCard(page, layout, layout.indexOf(page.caption_transform_panel))
        yield from _gui_slice.checkpoint()
        # 2026-12-04: what shows where the picture leaves the canvas open (one setting per project).
        # 2026-12-05: the card opens from 「•••」→ 设置 → 画布背景…; until then it waits off the page.
        from .canvas_background_ui import build_canvas_background_card
        page._canvas_background_holder = QWidget(page)
        page._canvas_background_holder.hide()
        build_canvas_background_card(page, QVBoxLayout(page._canvas_background_holder), FoldCard, SegmentedControl,
                                     SliderValueRow, field_row)
        yield from _gui_slice.checkpoint()

        # ADR-0005（四十五轮）：绿幕抠像（Ultra Key）。开关在卡片标题右边。
        page.video_key_enabled = QCheckBox()
        page.video_key_enabled.setProperty("softSwitch", True)
        bind_text(page.video_key_enabled, '启用抠像', property='accessibleName')
        bind_text(page.video_key_enabled, '启用抠像', property='toolTip')
        yield from _gui_slice.checkpoint()
        page.video_key_enabled.toggled.connect(page._video_effects_control_committed)
        chroma_card = FoldCard("绿幕抠像", expanded=False, trailing=page.video_key_enabled)
        page.video_chroma_card = chroma_card
        chroma = chroma_card.body_layout
        yield from _gui_slice.checkpoint()
        # 2026-12-08 (draft C, painted from its own sizes): before and after side by side; one wide
        # button holds the colour in force, the pipette and the colour's value.
        from .chroma_key_card import ChromaCompare, ChromaKeyPreview, PickButton
        from .mask_draft_kit import SpinSliderRow, Switch
        chroma_card.setProperty('summaryWhenOpen', True)         # 「已启用」 stays beside the switch
        chroma_card.set_expanded(chroma_card.is_expanded(), notify=False)
        page.video_key_compare = ChromaCompare()
        bind_text(page.video_key_compare, '左边是抠像前，右边是抠像后；拖中间的把手比较。先吸取背景颜色，再拖「抠多狠」到背景刚好消失。',
                  property='toolTip')
        chroma.addWidget(page.video_key_compare)
        yield from _gui_slice.checkpoint()
        page.video_key_pick = PickButton()
        bind_text(page.video_key_pick, '点一下，再到预览画面（或上面的小图）里点要抠掉的颜色', property='toolTip')
        # The colour square inside it opens the palette; the value beside it is the colour in force.
        page.video_key_color, page.video_key_color_hex = page.video_key_pick.swatch, page.video_key_pick.value
        bind_text(page.video_key_color, '要抠掉的颜色（默认抠绿）；点这里从色板里选', property='toolTip')
        page.video_key_color.clicked.connect(page._video_key_color_clicked)
        chroma.addWidget(page.video_key_pick)
        yield from _gui_slice.checkpoint()
        page.video_key_preview = ChromaKeyPreview(page, page.video_key_compare, page.video_key_pick)

        def key_spin(name: str, maximum: float) -> ScrubDoubleSpinBox:
            control = ScrubDoubleSpinBox()
            control.setObjectName(name)
            control.setRange(0.0, maximum)
            control.setDecimals(0)
            control.setSingleStep(1.0)
            control.setSuffix(" %")
            control.valueChanged.connect(page._video_effects_control_preview)
            control.editingFinished.connect(page._video_effects_control_committed)
            return control

        page.video_key_similarity = key_spin("video_key_similarity", 100.0)
        yield from _gui_slice.checkpoint()
        page.video_key_similarity.setValue(32)
        bind_text(page.video_key_similarity, '颜色距离阈值：越大抠得越狠', property='toolTip')
        page._video_slider_rows.append(SpinSliderRow(None, "抠多狠", page.video_key_similarity,
                                                     page._video_effects_control_committed))
        chroma.addWidget(page._video_slider_rows[-1])
        yield from _gui_slice.checkpoint()
        page.video_key_smoothness = key_spin("video_key_smoothness", 100.0)
        page.video_key_smoothness.setValue(10)
        bind_text(page.video_key_smoothness, '边缘渐变带宽：越大过渡越柔和', property='toolTip')
        page._video_slider_rows.append(SpinSliderRow(None, "边缘柔和", page.video_key_smoothness,
                                                     page._video_effects_control_committed))
        yield from _gui_slice.checkpoint()
        chroma.addWidget(page._video_slider_rows[-1])
        page.video_key_spill = Switch(None, "去掉边缘的绿边")
        page.video_key_spill.setChecked(True)
        yield from _gui_slice.checkpoint()
        page.video_key_spill.toggled.connect(page._video_effects_control_committed)
        chroma.addWidget(page.video_key_spill)
        clip_layout.addWidget(chroma_card)
        yield from _gui_slice.checkpoint()
        # 2026-11-30：打码（马赛克 / 模糊 / 色块，自动跟踪）。
        from .studio_redaction import build_redaction_card
        build_redaction_card(page, FoldCard, SegmentedControl, SliderValueRow, field_row)
        yield from _gui_slice.checkpoint()

        def refresh_video_summaries(*_args) -> None:
            def number(control):
                return "—" if control.specialValueText() else f"{round(control.value(), 1):g}"
            scale = (number(page.video_scale_x) if page.video_scale_x.value() == page.video_scale_y.value()
                     else f"{number(page.video_scale_x)}×{number(page.video_scale_y)}")
            angle = f"{number(page.video_rotation)}°"
            rows = getattr(page, 'space_rows', None)
            if rows is not None and not rows.list.rows['orientation'].isHidden():
                # 2026-12-10: a 3D layer turns with 方向, so its angle is the summary's (X/Y/Z).
                angle = "/".join(number(box) for box in rows.facing) + "°"
            motion_card.set_summary(f"{scale}% · {angle} · {number(page.video_opacity)}%")
            chroma_card.set_summary('已启用' if page.video_key_enabled.isChecked() else '未启用')
            for row in page._video_slider_rows:
                row.sync()
            page.layer_cards.refresh()
            page.shape_card.refresh()
            page.text_card.refresh()
            page.paint_card.refresh()
            page.puppet_card.refresh()

        page._refresh_video_summaries = refresh_video_summaries
        for control in page.video_transform_controls:
            control.valueChanged.connect(refresh_video_summaries)
        page.video_blend_mode.currentIndexChanged.connect(refresh_video_summaries)
        yield from _gui_slice.checkpoint()
        page.video_key_enabled.toggled.connect(refresh_video_summaries)
        refresh_video_summaries()

        audio_box = QGroupBox("声音与混音")
        audio_box.setObjectName("videoInspectorSection")
        yield from _gui_slice.checkpoint()
        audio_layout = QVBoxLayout(audio_box)
        audio_layout.setSpacing(10)
        page.video_audio_enabled = QCheckBox("此片段启用音频")
        page.video_audio_enabled.toggled.connect(page._video_clip_audio_toggled)
        yield from _gui_slice.checkpoint()
        audio_layout.addWidget(page.video_audio_enabled)
        page.video_audio_solo = QCheckBox("S · Solo / 独听此轨")
        page.video_audio_solo.toggled.connect(page._video_audio_solo_toggled)
        audio_layout.addWidget(page.video_audio_solo)
        yield from _gui_slice.checkpoint()
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("混音方式"))
        page.video_audio_mode = QComboBox()
        # 2026-09-06（四图反馈·图二）：全部混音=取消唯一 master，V1/V2 同时出声。
        page.video_audio_mode.addItem("所有轨道混音", "mix_all")
        yield from _gui_slice.checkpoint()
        page.video_audio_mode.addItem("旧版指定声音（兼容）", "manual")
        page.video_audio_mode.activated.connect(page._video_audio_mode_changed)
        mode_row.addWidget(page.video_audio_mode, 1)
        audio_layout.addLayout(mode_row)
        yield from _gui_slice.checkpoint()
        master_row = QHBoxLayout()
        master_row.addWidget(QLabel("旧版指定轨"))
        page.video_audio_master = QComboBox()
        page.video_audio_master.activated.connect(page._video_audio_master_changed)
        yield from _gui_slice.checkpoint()
        master_row.addWidget(page.video_audio_master, 1)
        audio_layout.addLayout(master_row)
        page.video_audio_owner_label = QLabel("当前声音：-")
        page.video_audio_owner_label.setWordWrap(True)
        yield from _gui_slice.checkpoint()
        audio_layout.addWidget(page.video_audio_owner_label)
        clip_layout.addWidget(audio_box)
        # Retain legacy inspector state bindings for old projects, while all
        # user-facing sound operations live on the corresponding A lane.
        audio_box.hide()
        # Defaults for newly applied transitions: secondary, collapsed, last.
        from .studio_transition_ui import create_default_durations
        yield from _gui_slice.checkpoint()
        create_default_durations(page, clip_layout)
        from .chapter_bar_ui import build_chapter_bar_card
        build_chapter_bar_card(page, layout)
        page.shot_review_button = QPushButton(tr('镜头检测 · 检查剪点残帧'))
        page.shot_review_button.setObjectName('studioButton')
        from .studio_widgets import _icon as shot_icon
        page.shot_review_button.setIcon(shot_icon('fa5s.film'))
        def open_shots():
            from .shot_review_ui import open_shot_review
            open_shot_review(page)
        page.shot_review_button.clicked.connect(open_shots)
        layout.insertWidget(1, page.shot_review_button)
        # 2026-12-10 (user): the line about sound living on the A lanes is gone (it took a row).
        yield from _gui_slice.checkpoint()
        layout.addStretch(1)
        for control in [
            *page.video_transform_controls, page.video_fit_mode, page.video_audio_enabled, page.video_audio_solo,
            page.video_blend_mode, page.video_key_enabled, page.video_key_color,
            page.video_key_similarity, page.video_key_smoothness, page.video_key_spill,
        ]:
            control.setEnabled(False)
        # Nothing is selected yet: blank fields, not "缩放 1.00%" / "不透明度 0.00%".
        show_placeholders = getattr(page, "_show_video_transform_placeholders", None)
        yield from _gui_slice.checkpoint()
        if callable(show_placeholders):
            show_placeholders(True)
        return panel

    def _scroll_context_panel(self, panel: QWidget) -> QScrollArea:
        page = self.page
        area = QScrollArea()
        area.setObjectName("contextScroll")
        area.viewport().setObjectName("contextViewport")
        area.viewport().setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        if not panel.objectName():
            panel.setObjectName("contextContent")
        panel.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        panel.setMinimumWidth(0)
        panel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        area.setMinimumWidth(0)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(panel)
        self._register_context_wheels(panel, area)
        return area

    def _register_context_wheels(self, panel, area):
        page = self.page
        if not hasattr(page, "_wheel_scroll_owners"):
            page._wheel_scroll_owners = {}
        for control_type in (QComboBox, QAbstractSpinBox, QSlider):
            for control in panel.findChildren(control_type):
                control.installEventFilter(page)
                page._wheel_scroll_owners[control] = area

    def _self_scrolling_context_panel(self, panel: QWidget, area: QScrollArea) -> QWidget:
        """A tab whose panel owns its scroll regions (no outer scroll around them).

        The clip assistant's candidate list must be the one main scroll region;
        an outer scroll area around it nested list-in-scroll-in-scroll.
        """
        page = self.page
        if not panel.objectName():
            panel.setObjectName("contextContent")
        panel.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        panel.setMinimumWidth(0)
        if not hasattr(page, "_wheel_scroll_owners"):
            page._wheel_scroll_owners = {}
        for control_type in (QComboBox, QAbstractSpinBox, QSlider):
            for control in area.widget().findChildren(control_type):
                control.installEventFilter(page)
                page._wheel_scroll_owners[control] = area
        return panel

    def _ai_panel(self) -> QWidget:
        from ..design.gui_slices import finish
        return finish(self._ai_panel_steps())

    def _ai_panel_steps(self):
        from ..design.gui_slices import GuiSlice, GUI_YIELD
        _gui_slice = GuiSlice()
        page = self.page
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        yield from _gui_slice.checkpoint()
        # 2026-10-23 (user's design B): three numbered cards — the service,
        # the style request and generate + apply — with the less used tools
        # as quiet links under them. Every control and its signals as before.
        from ..design.soft_widgets import CaptionField, WrapLayout, flexible_combo, soft_card, step_badge
        layout.setSpacing(12)
        page.ai_empty_state = QLabel("先描述字幕视觉要求，再生成可编辑的视觉与动效方案。", panel)
        page.ai_empty_state.setObjectName("contextEmpty")
        yield from _gui_slice.checkpoint()
        page.ai_empty_state.setWordWrap(True)
        page.ai_empty_state.hide()

        def step_header(number, title, trailing=None):
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(step_badge(number))
            heading = QLabel(title)
            heading.setObjectName("softCardTitle")
            row.addWidget(heading)
            row.addStretch(1)
            if trailing is not None:
                row.addWidget(trailing)
            return row

        provider_card, provider_layout = soft_card()
        yield from _gui_slice.checkpoint()
        page.ai_provider = StudioComboBox()
        models = page.runtime_settings.get("models", {})
        current_service = get_active_service(page.runtime_settings)
        if current_service not in AI_SERVICE_SPECS or "structured_output" not in AI_SERVICE_SPECS[
            current_service
        ].get("capabilities", ()):
            current_service = "custom"
        yield from _gui_slice.checkpoint()
        for service_id, spec in AI_SERVICE_SPECS.items():
            if "structured_output" not in spec.get("capabilities", ()):
                continue
            page.ai_provider.addItem(str(spec["label"]), service_id)
        page.ai_provider.setCurrentIndex(max(0, page.ai_provider.findData(current_service)))
        page.ai_model = StudioComboBox()
        page.ai_model.setEditable(True)
        yield from _gui_slice.checkpoint()
        service = AI_SERVICE_SPECS.get(current_service, AI_SERVICE_SPECS["custom"])
        resolved = active_service_values(page.runtime_settings, stage="polish")
        configured_model = str(resolved.get("model") or models.get("polish_model") or "")
        model_values = list(service_model_catalog(page.runtime_settings, current_service))
        yield from _gui_slice.checkpoint()
        if configured_model and configured_model not in model_values:
            model_values.insert(0, configured_model)
        for model_id in dict.fromkeys(item for item in model_values if item):
            page.ai_model.addItem(model_id, model_id)
        page.ai_model.setCurrentText(configured_model or str(service.get("model") or ""))
        page.ai_provider_status = StatusBadge("REQUESTING")
        yield from _gui_slice.checkpoint()
        bind_text(page.ai_provider_status, '● 检测中')
        provider_layout.addLayout(step_header(1, "生成服务", page.ai_provider_status))
        service_row = QHBoxLayout()
        service_row.setSpacing(6)
        yield from _gui_slice.checkpoint()
        service_row.addWidget(CaptionField("服务商", page.ai_provider), 1)
        service_row.addWidget(CaptionField("模型（可输入）", page.ai_model), 1)
        provider_layout.addLayout(service_row)
        page.ai_provider_capabilities = QLabel()
        yield from _gui_slice.checkpoint()
        page.ai_provider_capabilities.setObjectName("softMeta")
        page.ai_provider_capabilities.setWordWrap(True)
        provider_layout.addWidget(page.ai_provider_capabilities)
        credential_row = QHBoxLayout()
        yield from _gui_slice.checkpoint()
        credential_row.setSpacing(8)
        page.ai_provider_credential = QLabel("凭据：正在解析")
        page.ai_provider_credential.setObjectName("softMeta")
        page.ai_provider_credential.setWordWrap(True)
        yield from _gui_slice.checkpoint()
        credential_row.addWidget(page.ai_provider_credential, 1)
        page.ai_provider_settings = QPushButton("前往设置")
        page.ai_provider_settings.setObjectName("studioButton")
        page.ai_provider_settings.setProperty("softRole", "tint")
        yield from _gui_slice.checkpoint()
        page.ai_provider_settings.setProperty("softSize", "sm")
        page.ai_provider_settings.clicked.connect(page._open_ai_provider_settings)
        credential_row.addWidget(page.ai_provider_settings)
        provider_layout.addLayout(credential_row)
        yield from _gui_slice.checkpoint()
        page.ai_provider_health = QLabel("状态：未检测")
        page.ai_provider_health.setObjectName("softMeta")
        page.ai_provider_health.setWordWrap(True)
        provider_layout.addWidget(page.ai_provider_health)
        yield from _gui_slice.checkpoint()
        probe_row = WrapLayout(spacing=6, fill=True)
        page.ai_test_connection = QPushButton("测试连接")
        page.ai_test_connection.setObjectName("studioButton")
        page.ai_test_connection.clicked.connect(
            lambda: page._start_ai_provider_probe(
                str(page.ai_provider.currentData() or "custom"), force=True
            )
        )
        yield from _gui_slice.checkpoint()
        probe_row.addWidget(page.ai_test_connection)
        page.ai_refresh_models = QPushButton("刷新模型")
        page.ai_refresh_models.setObjectName("studioButton")
        page.ai_refresh_models.clicked.connect(lambda: page._start_ai_provider_probe(
            str(page.ai_provider.currentData() or 'custom'),refresh_models=True))
        yield from _gui_slice.checkpoint()
        probe_row.addWidget(page.ai_refresh_models)
        page.ai_network_detail_toggle=QPushButton("技术详情")
        bind_text(page.ai_network_detail_toggle, '技术详情 / 网络诊断', property='toolTip')
        page.ai_network_detail_toggle.setCheckable(True)
        yield from _gui_slice.checkpoint()
        probe_row.addWidget(page.ai_network_detail_toggle)
        for button in (page.ai_test_connection, page.ai_refresh_models, page.ai_network_detail_toggle):
            button.setProperty("softSize", "sm")
            button.setProperty("flexibleWidth", True)
            button.setMinimumWidth(0)
        provider_layout.addLayout(probe_row)
        page.ai_network_detail=QPlainTextEdit()
        yield from _gui_slice.checkpoint()
        page.ai_network_detail.setReadOnly(True)
        page.ai_network_detail.setMaximumHeight(150)
        page.ai_network_detail.hide()
        page.ai_network_detail_toggle.toggled.connect(page.ai_network_detail.setVisible)
        yield from _gui_slice.checkpoint()
        provider_layout.addWidget(page.ai_network_detail)
        account_row=QHBoxLayout()
        page.ai_cli_login=QPushButton("打开官方 Codex 登录")
        page.ai_cli_logout=QPushButton("退出 Codex 登录")
        yield from _gui_slice.checkpoint()
        page.ai_cli_login.clicked.connect(lambda:page._ai_cli_account_action("login"))
        page.ai_cli_logout.clicked.connect(lambda:page._ai_cli_account_action("logout"))
        for button in (page.ai_cli_login,page.ai_cli_logout):
            button.setObjectName("studioButton")
            account_row.addWidget(button)
            button.setVisible(str(page.ai_provider.currentData())=="codex_cli")  # parent first
        provider_layout.addLayout(account_row)
        yield from _gui_slice.checkpoint()
        page.ai_provider.currentIndexChanged.connect(page._ai_design_provider_changed)
        page.ai_model.currentTextChanged.connect(page._ai_design_model_changed)
        page._refresh_ai_design_provider_summary()
        layout.addWidget(provider_card)
        yield from _gui_slice.checkpoint()
        page.ai_provider_section = provider_card

        prompt_card, prompt_layout = soft_card()
        prompt_layout.addLayout(step_header(2, "描述字幕风格"))
        page.ai_prompt = QPlainTextEdit()
        yield from _gui_slice.checkpoint()
        page.ai_prompt.setObjectName("aiPromptInput")
        bind_text(page.ai_prompt, '输入主题即可，例如：初音未来风格 / Minecraft像素风格。\n也可以补充构图、色彩、动作或参考；系统会展开成完整作品。', property='placeholderText')
        # 十六轮用户反馈：原框过高且不像输入框——收敛为两行高的明确输入区。
        page.ai_prompt.setMinimumHeight(64)
        page.ai_prompt.setMaximumHeight(96)
        yield from _gui_slice.checkpoint()
        prompt_layout.addWidget(page.ai_prompt)
        # 二十三轮：效果范围双模式——特效字幕（元素集中字幕带，不碍画面）/
        # 全画面动效（大出入场+元素遍布画面）。默认特效字幕。
        page.ai_effect_scope = QComboBox()
        page.ai_effect_scope.addItem("特效字幕", "subtitle")
        page.ai_effect_scope.addItem("全画面动效", "fullscreen")
        bind_text(page.ai_effect_scope, '特效字幕把元素集中在文字附近。全画面动效可使用整个画面。', property='toolTip')
        yield from _gui_slice.checkpoint()
        page.ai_candidate_mode = QComboBox()
        from .design_effort_ui import caption_detail_combo, caption_design_extras, effort_combo, WAIT_NOTE
        page.ai_candidate_concurrency = QComboBox()
        yield from _gui_slice.checkpoint()
        page.ai_effort = effort_combo(page, 'caption')
        page.ai_wait_mode = QComboBox()
        for label, value in [('最长 30 分钟','long30'),('最长 15 分钟','long15'),
                             ('最长 60 分钟','long60'),('自定义时限','configured')]:
            page.ai_wait_mode.addItem(label,value)
        yield from _gui_slice.checkpoint()
        bind_text(page.ai_wait_mode, WAIT_NOTE, property='toolTip')
        page.ai_wait_mode.setCurrentIndex(max(0,page.ai_wait_mode.findData(
            models.get('ai_design_wait_mode','long30'))))
        options = QGridLayout()
        options.setHorizontalSpacing(6)
        yield from _gui_slice.checkpoint()
        options.setVerticalSpacing(6)
        options.addWidget(CaptionField("创作方式", caption_detail_combo(page)), 0, 0, 1, 2)
        options.addWidget(CaptionField("候选", page.ai_candidate_mode), 1, 0, 1, 2)
        for index, (caption, combo) in enumerate((
            ("思考强度", page.ai_effort), ("同时进行", page.ai_candidate_concurrency),
            ("效果范围", page.ai_effect_scope), ("时限", page.ai_wait_mode),
        )):
            options.addWidget(CaptionField(caption, combo), 2 + index // 2, index % 2)
        options.setColumnStretch(0, 1)
        options.setColumnStretch(1, 1)
        yield from _gui_slice.checkpoint()
        prompt_layout.addLayout(options)
        from .title_controls import install as install_art_controls
        install_art_controls(page, prompt_layout)
        caption_design_extras(page, prompt_layout)
        from .vision_reference_ui import install as install_vision_references
        install_vision_references(page, prompt_layout)
        layout.addWidget(prompt_card)
        page.ai_prompt_section = prompt_card

        actions_card, actions = soft_card()
        yield from _gui_slice.checkpoint()
        actions.addLayout(step_header(3, "生成并应用"))
        page.ai_design_target_label = QLabel('当前设计对象：未选择字幕')
        page.ai_design_target_label.setObjectName("softMeta")
        page.ai_design_target_label.setWordWrap(True)
        yield from _gui_slice.checkpoint()
        actions.addWidget(page.ai_design_target_label)
        page.ai_generate = QPushButton("生成字幕设计")
        page.ai_generate.setObjectName("studioPrimary")
        page.ai_generate.setProperty("softSize", "lg")
        yield from _gui_slice.checkpoint()
        install_themed_icon(page.ai_generate, "fa5s.magic", "on_accent")
        page.ai_generate.clicked.connect(page._request_ai_suggestion)
        actions.addWidget(page.ai_generate)
        page.ai_resume_saved_button=QPushButton('继续已保存的草稿…')
        yield from _gui_slice.checkpoint()
        page.ai_resume_saved_button.setObjectName('studioButton')
        page.ai_resume_saved_button.clicked.connect(lambda:page._theme_drafts().open_saved_response())
        page.ai_copy_diagnostics = QPushButton("复制诊断")
        page.ai_copy_diagnostics.setObjectName("studioButton")
        yield from _gui_slice.checkpoint()
        page.ai_copy_diagnostics.clicked.connect(page._copy_ai_provider_diagnostics)
        # 2026-09-02: 「本地备选」按钮移除——旧 ASS 动效回退已被内置网页主题
        # 兜底取代（生成失败时自动套 fallback_web_theme）。保留兼容属性，
        # flow 侧的 getattr(...) 引用照常工作但永不显示。
        page.ai_use_local_fallback = QPushButton("本地备选", panel)
        page.ai_use_local_fallback.setObjectName("studioButton")
        page.ai_use_local_fallback.hide()
        yield from _gui_slice.checkpoint()
        result_row = QHBoxLayout()
        result_row.setSpacing(6)
        apply_scope = QComboBox()
        apply_scope.setObjectName("studioCombo")
        yield from _gui_slice.checkpoint()
        apply_scope.addItem("当前字幕", "current")
        apply_scope.addItem("该说话人字幕", "speaker")
        apply_scope.addItem("全部字幕", "all")
        flexible_combo(apply_scope)
        yield from _gui_slice.checkpoint()
        apply_scope.setProperty("softSize", "lg")
        page.ai_apply_scope = apply_scope
        result_row.addWidget(apply_scope, 2)
        apply_button = QPushButton("应用到当前字幕")
        yield from _gui_slice.checkpoint()
        page.ai_apply_button = apply_button
        apply_button.setEnabled(False)
        apply_button.setObjectName("studioPrimary")
        apply_button.setProperty("flexibleWidth", True)
        yield from _gui_slice.checkpoint()
        apply_button.setProperty("softSize", "lg")  # the step's main action stays 40 px tall
        apply_button.clicked.connect(page._apply_ai_preview)
        result_row.addWidget(apply_button, 3)
        actions.addLayout(result_row)
        yield from _gui_slice.checkpoint()
        page.ai_application_status = QLabel('当前字幕尚未应用方案')
        page.ai_application_status.setObjectName('softMeta')
        page.ai_application_status.setWordWrap(True)
        actions.addWidget(page.ai_application_status)
        yield from _gui_slice.checkpoint()
        result_row = WrapLayout(spacing=6, fill=True)
        save_button = QPushButton("保存样式")
        page.ai_save_style_button = save_button
        save_button.setEnabled(False)
        yield from _gui_slice.checkpoint()
        save_button.setObjectName("studioButton")
        save_button.clicked.connect(page._save_ai_design_presets)
        result_row.addWidget(save_button)
        ignore_button = QPushButton("清除")
        yield from _gui_slice.checkpoint()
        ignore_button.setObjectName("studioButton")
        ignore_button.clicked.connect(page._ignore_ai_preview)
        result_row.addWidget(ignore_button)
        page.ai_local_polish_button = QPushButton('本地精修文字…')
        yield from _gui_slice.checkpoint()
        page.ai_local_polish_button.setObjectName('studioButton')
        from ..caption_design.theme_local_polish import open_polish_dialog
        page.ai_local_polish_button.clicked.connect(lambda: open_polish_dialog(page))
        page.ai_local_polish_button.setEnabled(False)
        yield from _gui_slice.checkpoint()
        result_row.addWidget(page.ai_local_polish_button)
        # 2026-11-20 (user): AI 设计 can also add the lively Markdown marks; it marks the
        # captions of the apply range picked above (studio/lively_marks).
        page.ai_lively_marks_button = QPushButton('AI 生动标记')
        page.ai_lively_marks_button.setObjectName('studioButton')
        bind_text(page.ai_lively_marks_button,
                  '让 AI 给上面所选范围的字幕加粗体、重点、删除线和标题；不改文字，可一步撤销', property='toolTip')
        from .lively_marks import run_lively_marks
        page.ai_lively_marks_button.clicked.connect(
            lambda: run_lively_marks(page, scope=str(page.ai_apply_scope.currentData() or 'current')))
        result_row.addWidget(page.ai_lively_marks_button)
        for button in (save_button, ignore_button, page.ai_local_polish_button, page.ai_lively_marks_button):
            button.setProperty("softSize", "sm")
            button.setProperty("flexibleWidth", True)
            button.setMinimumWidth(0)
        actions.addLayout(result_row)
        page.ai_transform_hint = QLabel('可编辑主题 · 拖动字幕移动，拖动角点等比缩放；双击改字。')
        yield from _gui_slice.checkpoint()
        page.ai_transform_hint.setObjectName('softMeta')
        page.ai_transform_hint.setWordWrap(True)
        page.ai_transform_hint.hide()
        actions.addWidget(page.ai_transform_hint)
        yield from _gui_slice.checkpoint()
        from ..caption_design.theme_application_ui import install_application_status
        install_application_status(page)
        layout.addWidget(actions_card)
        # Quiet links for the less used tools (导入档案 joins further below).
        links = QWidget()
        yield from _gui_slice.checkpoint()
        page._ai_link_row = WrapLayout(links, spacing=2, fill=False, center=True)
        for button in (page.ai_resume_saved_button, page.ai_copy_diagnostics):
            button.setProperty("softRole", "ghost")
            button.setProperty("softSize", "sm")
            page._ai_link_row.addWidget(button)
        layout.addWidget(links)

        suggestion_card, suggestion_layout = page._context_card("设计草稿")
        yield from _gui_slice.checkpoint()
        suggestion_card.setProperty("softCard", True)
        page.ai_suggestion_card = suggestion_card
        page.ai_suggestion_title = QLabel("尚未生成当前视觉方案")
        page.ai_suggestion_title.setObjectName("cardMeta")
        yield from _gui_slice.checkpoint()
        suggestion_layout.addWidget(page.ai_suggestion_title)
        page.ai_gradient_swatch = QLabel()
        page.ai_gradient_swatch.setFixedHeight(18)
        page.ai_gradient_swatch.setStyleSheet("background:#343a38; border-radius:4px;")
        yield from _gui_slice.checkpoint()
        page.ai_gradient_swatch.hide()
        suggestion_layout.addWidget(page.ai_gradient_swatch)
        # 2026-09-02（十六轮用户指定）：单条大幅演示带——只保留字幕与近旁特效
        # （裁掉 16:9 上半空白），入场→持续→出场真实帧循环播放，看得更大更清楚。
        storyboard_wrap = QWidget()
        storyboard_wrap.setObjectName("aiStoryboardWrap")
        yield from _gui_slice.checkpoint()
        storyboard_col = QVBoxLayout(storyboard_wrap)
        storyboard_col.setContentsMargins(0, 2, 0, 2)
        storyboard_col.setSpacing(2)
        demo = QLabel("渲染中…")
        yield from _gui_slice.checkpoint()
        demo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        demo.setWordWrap(True)
        demo.setMinimumSize(300, 190)
        demo.setStyleSheet("background:#101018; border-radius:6px; color:#7f8aa0;")
        yield from _gui_slice.checkpoint()
        demo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        storyboard_col.addWidget(demo, 1)
        demo_caption = QLabel("特效字幕动画演示 · 入场 → 持续 → 出场（循环）")
        demo_caption.setObjectName("cardMeta")
        yield from _gui_slice.checkpoint()
        demo_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        storyboard_col.addWidget(demo_caption)
        six_grid = QGridLayout()
        six_grid.setSpacing(4)
        yield from _gui_slice.checkpoint()
        page.ai_storyboard_six_labels = []
        for index in range(6):
            label = bind_text(QLabel(), '分镜 {value0}', value0=index + 1)
            label.setMinimumSize(90,55)
            label.setMaximumHeight(90)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            label.setStyleSheet('background:#171b22; color:#a0a8b4;')
            six_grid.addWidget(label,index//3,index%3)
            page.ai_storyboard_six_labels.append(label)
        storyboard_col.addLayout(six_grid)
        page.ai_web_theme_demo_label = demo
        yield from _gui_slice.checkpoint()
        # 兼容旧 automation 引用：单框语义（十六轮起不再是三格）。
        page.ai_web_theme_storyboard_labels = [demo]
        storyboard_wrap.hide()
        suggestion_layout.addWidget(storyboard_wrap)
        page.ai_web_theme_storyboard_wrap = storyboard_wrap
        yield from _gui_slice.checkpoint()
        page.ai_variant_row = QVBoxLayout()
        page.ai_variant_buttons: list[QPushButton] = []
        suggestion_layout.addLayout(page.ai_variant_row)
        page.ai_preview = QPlainTextEdit()
        yield from _gui_slice.checkpoint()
        page.ai_preview.setObjectName("contextText")
        page.ai_preview.setReadOnly(True)
        bind_text(page.ai_preview, '生成后，这里会显示视觉设计配方，不会修改字幕文本。', property='placeholderText')
        page.ai_preview.setMinimumHeight(90)
        yield from _gui_slice.checkpoint()
        page.ai_preview.setMaximumHeight(180)
        suggestion_layout.addWidget(page.ai_preview)
        page.ai_confidence = QLabel("设计草稿是 AI 输出，不是输入框。")
        page.ai_confidence.setObjectName("cardMeta")
        yield from _gui_slice.checkpoint()
        page.ai_confidence.setWordWrap(True)
        suggestion_layout.addWidget(page.ai_confidence)
        page.ai_open_workbench = bind_text(QPushButton(), '打开候选工作台')
        page.ai_open_workbench.setObjectName('studioButton')
        page.ai_open_workbench.clicked.connect(lambda: page._theme_drafts().reopen_workbench())
        page.ai_open_workbench.hide()
        suggestion_layout.addWidget(page.ai_open_workbench)
        concepts_toggle = QPushButton('展开三个概念方向与评分依据')
        concepts_toggle.setObjectName('studioButton')
        yield from _gui_slice.checkpoint()
        concepts_toggle.setCheckable(True)
        page.ai_concept_details = QPlainTextEdit()
        page.ai_concept_details.setReadOnly(True)
        page.ai_concept_details.setMaximumHeight(200)
        yield from _gui_slice.checkpoint()
        page.ai_concept_details.hide()
        concepts_toggle.toggled.connect(page.ai_concept_details.setVisible)
        suggestion_layout.addWidget(concepts_toggle)
        suggestion_layout.addWidget(page.ai_concept_details)
        yield from _gui_slice.checkpoint()
        page.ai_concept_choice=StudioComboBox()
        bind_text(page.ai_concept_choice, '选择已保存的方向；不会重新请求候选', property='toolTip')
        page.ai_concept_choice.hide()
        page.ai_concept_choice.currentIndexChanged.connect(lambda _index:page._theme_drafts().select_concept(page.ai_concept_choice.currentData()))
        yield from _gui_slice.checkpoint()
        suggestion_layout.addWidget(page.ai_concept_choice)
        page.ai_quality_details = QLabel('校验结果将在六帧渲染后显示')
        page.ai_quality_details.setObjectName('cardMeta')
        page.ai_quality_details.setWordWrap(True)
        yield from _gui_slice.checkpoint()
        suggestion_layout.addWidget(page.ai_quality_details)
        repair_grid = QGridLayout()
        page.ai_directed_repair_buttons = []
        for index,(label,request,art_revision) in enumerate((
            ('修复动画','保留所有框体、角色、文字、配色和已认可动作意图，修复完整主体进出与低频持续细节：框体不能首帧硬切出现或末瞬消失。按主题设计可辨识的事件，不能只把上下渐隐换个方向。CRT可整机捕获、屏内一次失锁校正及线到点关机；木刻可刚性叠板扣合、刻槽显露、字纹随板收合。已否定主动作与扫白亮带允许相关HTML/CSS/MotionSpec修订，不属于保护项，显式用户锁仍保留。固定木纹/刻槽不循环或扫白，发光材质按真实时间变化；1.5/3/6秒保留核心事件，短句减少次要动作与行程，结束清场不能代替退出。',False),
            ('调整位置','把主字幕放到下三分之一安全区，避免长中文和说话人裁切；保留舞台构图',False),
            ('降低遮挡','仅调整不必要的外溢与留白；保留有实际承托的主题框、角色辨识、认可动效和可读性，不能以去框完成降低遮挡',False),
            ('增强设计感','保留主题框体、角色辨识、构图比例、接触关系和完整动效，分别增强框体与文字本身材质。CRT字需栅格磷光、微色差和玻璃后显像；木刻字需阴刻暗边、压印高光、纸木纹耦合和油墨厚薄；冰雪字需霜面冷反光。协调颜色、字体、框边厚度和装饰衔接，不去框或清空动作。必须比当前稿有具体可见提升，不能只恢复旧结构；动作问题使用“修复动画”。',True))):
            button = QPushButton(label)
            button.setObjectName('studioButton')
            button.setEnabled(False)
            button.clicked.connect(lambda _checked=False,text=request,art=art_revision:page._theme_drafts().repair(text,art_revision=art))
            repair_grid.addWidget(button,index//2,index%2)
            page.ai_directed_repair_buttons.append(button)
        yield from _gui_slice.checkpoint()
        suggestion_layout.addLayout(repair_grid)
        retry_row = QHBoxLayout()
        page.ai_retry_render_button = QPushButton('重试预览')
        page.ai_retry_theme_code_button = QPushButton('重试主题代码')
        yield from _gui_slice.checkpoint()
        page.ai_retry_theme_code_button.setEnabled(False)
        page.ai_retry_theme_code_button.clicked.connect(lambda:page._theme_drafts().retry_theme_code())
        page.ai_cancel_render_button = QPushButton('取消当前请求')
        page.ai_draft_diagnostics_button = QPushButton('复制草稿诊断')
        yield from _gui_slice.checkpoint()
        for button in (page.ai_retry_theme_code_button,page.ai_retry_render_button,page.ai_cancel_render_button,page.ai_draft_diagnostics_button):
            button.setObjectName('studioButton')
            retry_row.addWidget(button)
        page.ai_retry_render_button.setEnabled(False)
        page.ai_cancel_render_button.setEnabled(False)
        page.ai_retry_render_button.clicked.connect(lambda:page._theme_drafts().render())
        yield from _gui_slice.checkpoint()
        page.ai_cancel_render_button.clicked.connect(lambda:page._theme_drafts().cancel())
        def copy_draft_diagnostics():
            import json
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(json.dumps(page._theme_drafts().diagnostics(),ensure_ascii=False,indent=2))
        page.ai_draft_diagnostics_button.clicked.connect(copy_draft_diagnostics)
        suggestion_layout.addLayout(retry_row)
        yield from _gui_slice.checkpoint()
        page.ai_local_theme_button=QPushButton('使用本地稳定模板生成')
        page.ai_local_theme_button.setObjectName('studioButton')
        page.ai_local_theme_button.setEnabled(False)
        page.ai_local_theme_button.clicked.connect(lambda:page._theme_drafts().use_local_template())
        yield from _gui_slice.checkpoint()
        suggestion_layout.addWidget(page.ai_local_theme_button)
        page.ai_progress_bar = QProgressBar()
        page.ai_progress_bar.setTextVisible(False)
        page.ai_progress_bar.setRange(0, 100)
        yield from _gui_slice.checkpoint()
        page.ai_progress_bar.setValue(0)
        page.ai_progress_bar.setVisible(False)
        suggestion_layout.addWidget(page.ai_progress_bar)
        page.ai_stream_console = QPlainTextEdit()
        yield from _gui_slice.checkpoint()
        page.ai_stream_console.setObjectName("aiStreamConsole")
        page.ai_stream_console.setReadOnly(True)
        page.ai_stream_console.setMinimumHeight(150)
        page.ai_stream_console.setMaximumHeight(320)
        yield from _gui_slice.checkpoint()
        page.ai_stream_console.setMaximumBlockCount(800)
        page.ai_stream_console.setVisible(False)
        bind_text(page.ai_stream_console, 'AI 输出流（HTML/CSS 代码将实时显示在这里）', property='placeholderText')
        page.ai_stream_console.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        yield from _gui_slice.checkpoint()
        page.ai_stream_toggle = QPushButton('展开原始输出与技术详情')
        page.ai_stream_toggle.setObjectName('studioButton')
        page.ai_stream_toggle.setCheckable(True)
        page.ai_stream_toggle.toggled.connect(page.ai_stream_console.setVisible)
        yield from _gui_slice.checkpoint()
        suggestion_layout.addWidget(page.ai_stream_toggle)
        suggestion_layout.addWidget(page.ai_stream_console)
        suggestion_layout.setStretchFactor(page.ai_stream_console, 1)
        page.ai_raw_response_button = QPushButton("查看 AI 原始 JSON", suggestion_layout.parentWidget())
        yield from _gui_slice.checkpoint()
        page.ai_raw_response_button.setObjectName("studioButton")
        page.ai_raw_response_button.setCursor(Qt.CursorShape.PointingHandCursor)
        page.ai_raw_response_button.clicked.connect(page._show_ai_raw_response)
        # 2026-09-02：常显——用户需要每次运行的 JSON 记录来复盘与改进。
        page.ai_raw_response_button.setVisible(True)
        yield from _gui_slice.checkpoint()
        suggestion_layout.addWidget(page.ai_raw_response_button)
        # 特效字幕档案（十六轮：自然语言修改框已移入样式面板的「特效字幕调整」，
        # 这里只保留档案导出/导入）。
        refine_row = QWidget()
        refine_layout = QHBoxLayout(refine_row)
        refine_layout.setContentsMargins(0, 4, 0, 0)
        yield from _gui_slice.checkpoint()
        refine_layout.setSpacing(6)
        page.ai_export_archive_button = QPushButton("导出档案")
        page.ai_export_archive_button.setEnabled(False)
        page.ai_export_archive_button.setObjectName("studioButton")
        yield from _gui_slice.checkpoint()
        bind_text(page.ai_export_archive_button, '导出为独立档案（theme.html 双击即可播放动画演示 + theme.json）', property='toolTip')
        page.ai_export_archive_button.clicked.connect(page._export_ai_theme_archive)
        refine_layout.addWidget(page.ai_export_archive_button, 1)
        page.ai_import_archive_button = QPushButton("导入档案")
        yield from _gui_slice.checkpoint()
        page.ai_import_archive_button.setObjectName("studioButton")
        bind_text(page.ai_import_archive_button, '从 .2byte-theme 档案（theme.html/theme.json）载入主题', property='toolTip')
        page.ai_import_archive_button.clicked.connect(page._import_ai_theme_archive)
        # Existing archives must be importable before any AI draft exists.
        # The draft card and refinement row are deliberately hidden initially.
        page.ai_import_archive_button.setProperty("softRole", "ghost")
        yield from _gui_slice.checkpoint()
        page.ai_import_archive_button.setProperty("softSize", "sm")
        page._ai_link_row.insertWidget(1, page.ai_import_archive_button)
        page.ai_workshop_button = QPushButton("AI 字幕工坊…")
        page.ai_workshop_button.setObjectName("studioButton")
        yield from _gui_slice.checkpoint()
        bind_text(page.ai_workshop_button, '对话式精修已应用的特效字幕：预览真实动画 + 自然语言修改（也可双击视频画面）', property='toolTip')
        page.ai_workshop_button.clicked.connect(page._open_web_theme_workshop)
        refine_layout.addWidget(page.ai_workshop_button, 1)
        page.ai_refine_row = refine_row
        yield from _gui_slice.checkpoint()
        refine_row.hide()
        suggestion_layout.addWidget(refine_row)
        suggestion_card.hide()
        layout.addWidget(suggestion_card)
        yield from _gui_slice.checkpoint()
        # Compatibility fields remain for old automation hooks, but the
        # duplicate visual-design surface is no longer user-visible.
        page.ai_style_prompt = QLineEdit(panel)
        page.ai_style_prompt.hide()
        page.ai_style_result = QLabel(panel)
        page.ai_style_result.hide()
        yield from _gui_slice.checkpoint()
        layout.addStretch(1)
        return panel
