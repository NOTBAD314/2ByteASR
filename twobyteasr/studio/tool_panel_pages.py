"""Tool panel pages added by the 2026-12-03 layout (design ③) and their routing.

The right tool panel keeps one QTabWidget (``page.context_drawer``) whose
original six pages keep their indices. This module appends 蒙版 / 调色 /
关键帧, wraps 动效 so the effects-and-transitions library lives inside it,
routes "open X" requests to a page by stable id, and stores which pages the
user shows and in what order (an interface preference in QSettings, never in
the project file).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QFrame, QStyle, QStyledItemDelegate, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from .studio_context_tabs import CONTEXT_TAB_IDS

# Display order of drawer indices: AI 样式 动效 蒙版 调色 视频 剪辑 素材 素材库.
# 2026-12-04 (user): 关键帧 is no longer a page of its own; it is a section of 视频
# (like Premiere's effect controls). Its id stays valid and opens that section.
# 2026-12-10 (user): 素材库 (本机素材库) is a page of its own, right after 素材.
DEFAULT_ORDER = (0, 1, 2, 6, 7, 3, 4, 5, 8)
RETIRED_PAGES = {'keyframes'}
# 2026-12-06 (user): no 蒙版 page. Masks are drawn with the timeline's object mask tool and their
# settings sit in 视频; the drawer keeps an empty page at index 6 so stored indices stay valid.
WITHDRAWN_PAGES = {'mask'}


def _withdrawn():
    return {CONTEXT_TAB_IDS.index(item) for item in WITHDRAWN_PAGES}
PAGE_TITLES = {'ai': 'AI设计', 'style': '样式', 'motion': '动效', 'video': '视频', 'highlight': '剪辑助手',
               'media': '素材', 'mask': '蒙版', 'color': '调色', 'library': '素材库', 'keyframes': '关键帧'}
PAGE_ICONS = {'mask': 'fa5s.mask', 'color': 'fa5s.adjust', 'keyframes': 'fa5s.key'}
_ORDER_KEY = 'studio/tool_tabs/order'
_HIDDEN_KEY = 'studio/tool_tabs/hidden'


def _settings():
    return QSettings('2ByteASR', '2ByteASR')


def _ids(value):
    if isinstance(value, str):
        value = [part for part in value.split(',') if part]
    return [str(item) for item in (value or ()) if str(item) in CONTEXT_TAB_IDS and str(item) not in RETIRED_PAGES]


def load_tab_layout(settings=None):
    """Return (order, hidden) as drawer indices; unknown ids are ignored."""
    settings = settings or _settings()
    order = [CONTEXT_TAB_IDS.index(item) for item in _ids(settings.value(_ORDER_KEY, ''))]
    hidden = {CONTEXT_TAB_IDS.index(item) for item in _ids(settings.value(_HIDDEN_KEY, ''))}
    if not order:
        return list(DEFAULT_ORDER), hidden | _withdrawn()
    media, library = page_index('media'), page_index('library')
    for index in DEFAULT_ORDER:
        if index in order:
            continue
        if index == library and media in order:
            order.insert(order.index(media) + 1, index)     # a saved order meets 素材库 beside 素材
        else:
            order.append(index)
    return order, hidden | _withdrawn()


def save_tab_layout(order, hidden, settings=None):
    settings = settings or _settings()
    settings.setValue(_ORDER_KEY, ','.join(CONTEXT_TAB_IDS[i] for i in order if 0 <= i < len(CONTEXT_TAB_IDS)))
    hidden = set(hidden) - _withdrawn()
    settings.setValue(_HIDDEN_KEY, ','.join(CONTEXT_TAB_IDS[i] for i in sorted(hidden) if 0 <= i < len(CONTEXT_TAB_IDS)))
    settings.sync()


def page_index(page_id):
    return CONTEXT_TAB_IDS.index(page_id)


def show_tool_panel(page, page_id):
    """Open the tool panel on one page (by stable id) and return that page's widget."""
    if page_id == 'keyframes':
        return show_keyframe_section(page)
    if page_id == 'mask':
        return show_mask_section(page)
    index = page_index(page_id)
    page._last_context_tab = page._picked_tool_page = index
    stack = getattr(page, 'context_stack', None)
    if stack is not None and stack.currentWidget() is not page.context_drawer:
        stack.setCurrentWidget(page.context_drawer)
    page.context_drawer.setCurrentIndex(index)
    page._show_context_panel_now(True)
    if page_id == 'color' and getattr(page, 'color_page', None) is not None:
        # Callers want the grading panel even before the page is painted.
        return page.color_page.ensure_panel()
    if page_id == 'library' and getattr(page, 'library_page', None) is not None:
        return page.library_page.ensure_panel()
    return page.context_drawer.widget(index)


# ---------------------------------------------------------------- management popup
class _ManagerRow(QStyledItemDelegate):
    """Drag dots, icon, name and an on/off switch (design M-Customize)."""

    SWITCH = QSize(30, 16)

    def _switch_rect(self, rect):
        return QRect(rect.right() - self.SWITCH.width() - 8, rect.center().y() - self.SWITCH.height() // 2 + 1,
                     self.SWITCH.width(), self.SWITCH.height())

    def paint(self, painter, option, index):
        from ..design.studio_theme import _active_theme
        theme = _active_theme(None)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(1, 1, -1, -1)
        if option.state & QStyle.StateFlag.State_Selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(QPen(QColor(theme.accent), 1) if option.state & QStyle.StateFlag.State_Selected else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent_soft if option.state & QStyle.StateFlag.State_Selected else theme.surface_elevated))
            painter.drawRoundedRect(rect, 7, 7)
        on = index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked.value or             index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
        muted = QColor(theme.text_muted)
        painter.setPen(muted)
        painter.drawText(QRect(rect.left() + 6, rect.top(), 12, rect.height()), Qt.AlignmentFlag.AlignVCenter, '⠿')
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if icon is not None:
            icon.paint(painter, QRect(rect.left() + 24, rect.center().y() - 8, 16, 16))
        painter.setPen(QColor(theme.text if on else theme.text_muted))
        painter.drawText(QRect(rect.left() + 48, rect.top(), rect.width() - 100, rect.height()),
                         Qt.AlignmentFlag.AlignVCenter, index.data(Qt.ItemDataRole.DisplayRole) or '')
        switch = self._switch_rect(rect)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.accent if on else theme.border_strong))
        painter.drawRoundedRect(switch, switch.height() / 2, switch.height() / 2)
        knob = switch.height() - 4
        x = switch.right() - knob - 2 if on else switch.left() + 2
        painter.setBrush(QColor('#ffffff'))
        painter.drawEllipse(QRect(x, switch.top() + 2, knob, knob))
        painter.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.Type.MouseButtonRelease and                 self._switch_rect(option.rect.adjusted(1, 1, -1, -1)).adjusted(-6, -6, 6, 6).contains(event.position().toPoint()):
            on = index.data(Qt.ItemDataRole.CheckStateRole) in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
            model.setData(index, Qt.CheckState.Unchecked if on else Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
            return True
        return False


class ToolPanelManager(QFrame):
    """Show / hide and drag to reorder the tool pages (design M-Customize)."""
    changed = Signal(list, set)

    def __init__(self, selector, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.selector = selector
        self.setObjectName('toolPanelManager')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel('工具面板')
        title.setObjectName('sectionTitle')
        head.addWidget(title)
        head.addStretch(1)
        reset = QPushButton('恢复默认')
        reset.setObjectName('toolPanelReset')
        reset.clicked.connect(self.reset)
        head.addWidget(reset)
        layout.addLayout(head)
        self.list = QListWidget(self)
        self.list.setObjectName('toolPanelList')
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setIconSize(QSize(16, 16))
        self.list.setSpacing(1)
        self.list.setItemDelegate(_ManagerRow(self.list))
        self.list.setMouseTracking(True)
        layout.addWidget(self.list)
        hint = QLabel('按住左边的点拖动改顺序。关掉的面板不占标签位置，随时可在这里加回。')
        hint.setWordWrap(True)
        hint.setObjectName('toolPanelHint')
        layout.addWidget(hint)
        self._fill(selector.order, selector.hidden)
        self.list.itemChanged.connect(lambda _item: self._emit())
        self.list.model().rowsMoved.connect(lambda *_args: self._emit())
        self.setFixedWidth(280)

    def _fill(self, order, hidden):
        self.list.blockSignals(True)
        self.list.clear()
        drawer = self.selector.drawer
        for index in order:
            if index in _withdrawn():
                continue
            item = QListWidgetItem(drawer.tabIcon(index), drawer.tabToolTip(index) or drawer.tabText(index))
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
            item.setCheckState(Qt.CheckState.Unchecked if index in hidden else Qt.CheckState.Checked)
            item.setSizeHint(QSize(0, 32))
            self.list.addItem(item)
        rows = sum(self.list.sizeHintForRow(row) + 2 * self.list.spacing() for row in range(self.list.count()))
        self.list.setFixedHeight(rows + 2 * self.list.frameWidth() + 4)
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.blockSignals(False)

    def state(self):
        order, hidden = [], set()
        for row in range(self.list.count()):
            item = self.list.item(row)
            index = int(item.data(Qt.ItemDataRole.UserRole))
            order.append(index)
            if item.checkState() != Qt.CheckState.Checked:
                hidden.add(index)
        if len(hidden) >= len(order):  # keep at least one page
            hidden.discard(order[0])
            self.list.blockSignals(True)
            self.list.item(0).setCheckState(Qt.CheckState.Checked)
            self.list.blockSignals(False)
        return order, hidden

    def _emit(self):
        order, hidden = self.state()
        self.changed.emit(order, hidden)

    def reset(self):
        self._fill(list(DEFAULT_ORDER), _withdrawn())
        self._emit()


def install_tab_management(page, selector):
    """Apply the saved order and wire the selector's manage button."""
    order, hidden = load_tab_layout()
    selector.set_layout(order, hidden)

    def apply(order, hidden):
        selector.set_layout(order, set(hidden) | _withdrawn())
        save_tab_layout(selector.order, selector.hidden)
        current = page.context_drawer.currentIndex()
        if current in selector.hidden and selector.visible_order():
            page.context_drawer.setCurrentIndex(selector.visible_order()[0])

    def open_manager():
        popup = ToolPanelManager(selector, page)
        popup.changed.connect(apply)
        anchor = selector.manage_button or selector
        point = anchor.mapToGlobal(anchor.rect().bottomRight())
        popup.adjustSize()
        popup.move(point.x() - popup.width(), point.y() + 4)
        popup.show()
        page._tool_panel_manager = popup
        return popup

    page.open_tool_panel_manager = open_manager
    selector.manageRequested.connect(open_manager)


# ---------------------------------------------------------------- 动效: captions + effects library
class _SearchBox(QLineEdit):
    """Down and Enter go on into what was found; Esc empties the box first."""
    entered = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.entered.emit()
        elif event.key() == Qt.Key.Key_Escape and self.text():
            self.clear()
        else:
            super().keyPressEvent(event)


_VIEW_KEY = 'studio/motion_page/view'


class MotionPage(QWidget):
    SEGMENTS = ('字幕动效', '画面效果', '过渡')
    KINDS = (None, 'effect', 'transition')
    """动效 page: 字幕动效 (caption motion), 画面效果 or 过渡 (the effects library filtered by kind)."""

    def __init__(self, page, motion_widget):
        super().__init__()
        self.page = page
        self.setObjectName('motionPageHost')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(10, 8, 10, 6)
        row.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.segments = []
        for index, text in enumerate(self.SEGMENTS):
            button = QPushButton(text)
            button.setObjectName('motionSegment')
            button.setCheckable(True)
            button.setMinimumHeight(30)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _checked=False, i=index: self.show_segment(i))
            self.group.addButton(button, index)
            self.segments.append(button)
            row.addWidget(button)
        self.segments[0].setChecked(True)
        layout.addLayout(row)
        # 2026-12-16 (user's pick, draft 3): the same effects as cards or as one line of text each.
        self.listing, self.text_view, self._rows = False, None, None
        self._wanted_view = str(_settings().value(_VIEW_KEY, 'cards'))      # built when the page is first shown
        layout.addLayout(self._search_row())
        self.stack = QStackedWidget(self)
        self.stack.addWidget(motion_widget)
        layout.addWidget(self.stack, 1)
        self.library = None
        self.transition_footer = None
        # 2026-12-04 (user's pick D): each half says how much the selection already carries.
        self.counts = []
        for button in self.segments:
            badge = QLabel(button)
            badge.setObjectName('motionSegmentCount')
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            badge.setFixedSize(16, 16)
            badge.hide()
            button.installEventFilter(self)
            self.counts.append(badge)
        self._counting = QTimer(self)
        self._counting.setSingleShot(True)
        self._counting.setInterval(0)
        self._counting.timeout.connect(self._count)
        self._wired = False
        self.refresh_theme_palette()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and watched in self.segments:
            self._place(self.segments.index(watched))
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._wired and hasattr(self.page, 'timeline'):      # the timeline is built after this page
            self._wired = True
            page = self.page
            for signal in (page.undo_stack.indexChanged, page.timeline.video_clip_selected, page.timeline.segment_selected):
                signal.connect(lambda *_: self.refresh_counts())
            page.timeline.transition_selected.connect(self._transition_chosen)
            self.set_view(self._wanted_view)
        self.refresh_counts()

    # ---- cards or text, and the search both share
    def _search_row(self):
        from ..i18n import bind_text, tr
        from .effects_stack_ui import icon_button
        row = QHBoxLayout()
        row.setContentsMargins(10, 0, 10, 8)
        row.setSpacing(6)
        self.search = _SearchBox()
        self.search.setObjectName('motionSearch')
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(1)
        self.search.setFixedHeight(32)
        self.search.setPlaceholderText(tr('搜名称、拼音或用途'))
        bind_text(self.search, '搜索动效、效果和过渡', property='accessibleName')
        self.search.textChanged.connect(self._searched)
        self.search.entered.connect(lambda: self.text_view.enter() if self.listing else None)
        row.addWidget(self.search, 1)
        switch = self._switch = QFrame()
        switch.setObjectName('motionViews')
        line = QHBoxLayout(switch)
        line.setContentsMargins(2, 2, 2, 2)
        line.setSpacing(2)
        self.views = {}
        for view, icon, tip in (('cards', 'fa5s.th-large', '卡片：每个都在动'), ('list', 'fa5s.list-ul', '文字清单：一行一个，点了才播')):
            button = self.views[view] = icon_button(icon, tip, name='motionView', checkable=True)
            button.setAutoExclusive(True)
            button.setFixedSize(28, 26)
            button.clicked.connect(lambda _=False, view=view: self.set_view(view))
            line.addWidget(button)
        self.views['cards'].setChecked(True)
        row.addWidget(switch)
        return row

    def refresh_theme_palette(self):
        import qtawesome as qta
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        theme = theme_definition(theme_key())
        for badge in self.counts:
            badge.setStyleSheet(f'QLabel#motionSegmentCount {{ background: {theme.accent}; color: {theme.text_on_accent};'
                                ' border-radius: 8px; font-size: 10px; font-weight: 700; padding: 0; }'
                                f' QLabel#motionSegmentCount[plain="true"] {{ background: transparent; color: {theme.text_muted};'
                                ' font-weight: 400; font-size: 11px; }')
        self._switch.setStyleSheet(f'QFrame#motionViews {{ background: {theme.surface}; border: 0; border-radius: 9px; }}'
                             ' QToolButton#motionView { background: transparent; border: 0; border-radius: 7px; }'
                             f' QToolButton#motionView:hover {{ background: {theme.surface_elevated}; }}'
                             f' QToolButton#motionView:checked {{ background: {theme.accent}; }}')
        for view, icon in (('cards', 'fa5s.th-large'), ('list', 'fa5s.list-ul')):
            self.views[view].setIcon(qta.icon(icon, color=theme.text_secondary, color_on=theme.text_on_accent))

    def set_view(self, view):
        """'cards' or 'list'; the choice is kept for the next start."""
        listing = view == 'list'
        self.views['list' if listing else 'cards'].setChecked(True)
        if listing == self.listing:
            return
        inspector = getattr(self.page, 'motion_inspector', None)
        self.listing = listing
        _settings().setValue(_VIEW_KEY, 'list' if listing else 'cards')
        targets = self.page.motion_targets
        if listing:
            if self.text_view is None:
                from .effects_list_view import EffectsListView
                self.text_view = EffectsListView(self.page, self)
                self.text_view.counted.connect(self._tell_counts)
                self.stack.addWidget(self.text_view)
            self.text_view.stand_at(inspector.stages[inspector.tabs.currentIndex()])
            self.text_view.hold_caption_targets(targets)
            self.text_view.rebuild()
        else:
            self.page.motion_panel.layout().addWidget(targets)
            targets.show()
            inspector.tabs.setCurrentIndex(inspector.stages.index(self.text_view.stage))
        self.show_segment(self.group.checkedId())
        self._searched(self.search.text())
        self.refresh_counts()

    def _searched(self, text):
        if self.listing:
            self.text_view.set_query(text)
            return
        if self.library is not None:
            self.library.query.setText(text)
        wanted = None
        if text.strip():
            if self._rows is None:
                from .effects_list_data import Rows
                self._rows = Rows(self.page)
            wanted = {row.ident for _title, rows in self._rows.search(text)[0] for row in rows}
        inspector = getattr(self.page, 'motion_inspector', None)
        if inspector is not None:
            inspector.show_only(wanted)

    def _transition_chosen(self, identity):
        """The text view opens the transition that was clicked on the timeline (the cards have their own way)."""
        if not (self.listing and self.isVisible() and self.group.checkedId() in (1, 2)):
            return
        from ..timeline.studio_transitions import KEY
        from .effects_library_ui import CATALOG
        look = next((row.get('look') or {} for row in self.page.project.studio_state.get(KEY, []) if row.get('id') == identity), {})
        if look.get('id') in CATALOG:
            self.text_view.reveal('transition:' + look['id'])
        else:
            self.show_segment(2)
            self.refresh_counts()

    def _tell_counts(self, counts):
        """Text view: how many each half holds, or how many of them the search found."""
        if self.listing:
            for index, count in enumerate(counts.values()):
                self.set_count(index, count, plain=not self.text_view.query)
            for index in range(len(counts)):              # their room depends on one another
                self._place(index)

    def _place(self, index):
        button, badge = self.segments[index], self.counts[index]
        words = button.fontMetrics().horizontalAdvance(button.text())
        if badge.property('plain'):                       # only a number to know: all three give way in a narrow panel
            badge.setVisible(all(each.fontMetrics().horizontalAdvance(each.text()) + 2 * count.width() + 8 <= each.width()
                                 for each, count in zip(self.segments, self.counts)))
        badge.move(min(button.width() - badge.width() - 4, (button.width() + words) // 2 + 5),
                   (button.height() - badge.height()) // 2)

    def set_count(self, index, count, plain=False):
        from ..i18n import tr
        badge = self.counts[index]
        if bool(badge.property('plain')) != plain:
            badge.setProperty('plain', plain)
            badge.style().unpolish(badge)
            badge.style().polish(badge)
        badge.setText(str(count) if count < 100 else '99+')
        badge.setFixedWidth(16 if count < 10 else 22 if count < 100 else 28)
        badge.setVisible(count > 0)
        says = '' if count <= 0 else tr('共 {count} 项', count=count) if self.listing else tr('已有 {count} 项', count=count)
        self.segments[index].setAccessibleDescription(says)
        self._place(index)

    def refresh_counts(self):
        """Recount on the next turn: several selection signals arrive for one click."""
        if self.isVisible():
            self._counting.start()

    def _count(self):
        if self.listing:
            self.text_view.refresh_state()
            return
        from ..timeline.studio_transitions import KEY
        from .effects_library_ui import CATALOG, entries, selected_target
        page, project = self.page, self.page.project
        captions = effects = seams = 0
        inspector = getattr(page, 'motion_inspector', None)
        if inspector is not None and project is not None and page.session._cue_lookup.get(page.selected_cue_id) is not None:
            captions = sum(bool(inspector.summary(stage)[1]) for stage in inspector.stages)
        if project is not None:
            try:
                effects = sum(entry.get('id') in CATALOG for entry in entries(project, selected_target(page)))
            except (ValueError, AttributeError):
                effects = 0
            seams = sum(row.get('media') == 'video' and row.get('edge') == 'seam' for row in project.studio_state.get(KEY, []))
        for index, count in enumerate((captions, effects, seams)):
            self.set_count(index, count)

    def ensure_library(self):
        if self.library is None:
            from .effects_library_ui import EffectsLibrary
            self.library = EffectsLibrary(self.page)
            self.page.effects_library = self.library
            self.stack.addWidget(self.library)
            self.library.query.setText(self.search.text())
        return self.library

    def set_transition_footer(self, widget):
        """Shown under the 过渡 list only (2026-12-05: 默认转场 moved here from the 视频 page).

        It scrolls inside at most ~40% of the page, so opening it never squeezes the list above.
        """
        from PySide6.QtWidgets import QFrame, QScrollArea
        self.transition_footer = widget
        area = self.transition_footer_area = QScrollArea(self)
        area.setObjectName('motionTransitionDefaults')
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(widget)
        area.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.layout().addWidget(area)
        self._fit_footer()
        area.setVisible(self.group.checkedId() == 2)

    def _fit_footer(self):
        area = getattr(self, 'transition_footer_area', None)
        if area is not None:
            area.setMaximumHeight(max(48, int(self.height() * .4)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_footer()

    def show_segment(self, index):
        if self.transition_footer is not None:
            self.transition_footer_area.setVisible(index == 2)
        if self.listing:
            from .effects_list_data import FAMILIES
            self.text_view.show_family(FAMILIES[index])
            self.stack.setCurrentWidget(self.text_view)
        elif index in (1, 2):
            library = self.ensure_library()
            library.set_kind(self.KINDS[index])
            self.stack.setCurrentWidget(library)
        else:
            self.stack.setCurrentIndex(0)
        self.segments[index].setChecked(True)


def library_in_front(page) -> bool:
    """动效 is the open page and it shows 画面效果 or 过渡.

    2026-12-04 (pick D): that half lists what the selected clip or cut point carries, so picking
    another one on the timeline must not flip the panel to 视频.
    """
    host = getattr(page, 'motion_page', None)
    return bool(host is not None and page.context_drawer.currentWidget() is host
                and (host.group.checkedId() in (1, 2) or host.listing and host.text_view.query))


def show_effects_library(page, kind='effect'):
    """Open 动效 on 画面效果 (kind 'effect') or 过渡 (kind 'transition'); answers the cards or the text view."""
    show_tool_panel(page, 'motion')
    host = page.motion_page
    host.show_segment(MotionPage.KINDS.index(kind) if kind in MotionPage.KINDS[1:] else 1)
    return host.text_view if host.listing else host.library


# ---------------------------------------------------------------- 蒙版
class MaskPageHost(QWidget):
    """Holds the object-mask panel; the controller places it here on first open."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setObjectName('maskPageHost')
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)
        self.layout_.setSpacing(0)
        self.placeholder = QWidget(self)
        idle = QVBoxLayout(self.placeholder)
        idle.setContentsMargins(16, 24, 16, 24)
        idle.setSpacing(10)
        text = QLabel('用时间轴工具里的「对象蒙版工具」（P）直接在画面上框出要打码、模糊或压字的对象；Alt 换矩形 / 椭圆 / 钢笔。')
        text.setWordWrap(True)
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        idle.addWidget(text)
        self.start_button = QPushButton('开始框选')
        self.start_button.setObjectName('maskStartButton')
        self.start_button.setMinimumHeight(36)
        self.start_button.clicked.connect(self._start)
        idle.addWidget(self.start_button)
        self.layout_.addWidget(self.placeholder)
        self.layout_.addStretch(1)

    def _start(self):
        choose = getattr(self.page, '_set_timeline_tool', None)
        if callable(choose):
            choose('object_mask')
        elif getattr(self.page, 'object_mask_button', None) is not None:
            self.page.object_mask_button.setChecked(True)

    def adopt(self, panel):
        if self.layout_.indexOf(panel) < 0:
            self.layout_.insertWidget(0, panel)
        return panel

    def add_section(self, widget):
        """A card that stays under the mask editor (2026-12-05: 绿幕抠像 moved here from 视频)."""
        self.layout_.insertWidget(self.layout_.count() - 1, widget)
        return widget

    def set_editing(self, editing):
        self.placeholder.setVisible(not editing)


def show_mask_section(page):
    """「蒙版」 opens 视频 with the 对象蒙版 card unfolded (2026-12-06: the page itself is gone)."""
    show_tool_panel(page, 'video')
    card = getattr(page, 'video_mask_card', None)
    if card is not None:
        card.set_expanded(True)
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QScrollArea
        area = card.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()

        def to_top():
            # 2026-12-08: the card is taller than the gap ensureWidgetVisible left for it (its first
            # line showed at the bottom edge). Its title goes to the top of the page instead.
            inner = area.widget()
            if inner is not None and inner.isAncestorOf(card):
                area.verticalScrollBar().setValue(max(0, card.mapTo(inner, QPoint(0, 0)).y() - 6))
        if area is not None:
            QTimer.singleShot(0, to_top)
    return page.mask_page


def sync_mask_mode(page, index, previous):
    """Entering 蒙版 turns mask editing on; leaving turns it off unless tracking runs."""
    button = getattr(page, 'object_mask_button', None)
    if button is None:
        return
    mask = page_index('mask')
    if index == mask and not button.isChecked():
        button.setChecked(True)
    elif previous == mask and index != mask and button.isChecked():
        controller = getattr(getattr(page, 'video', None), 'object_masks', None)
        if controller is None or not getattr(controller, 'tracking', None):
            button.setChecked(False)


# ---------------------------------------------------------------- 素材库
class LibraryPageHost(QWidget):
    """素材库 page: 本机素材库 as a tool page of its own (2026-12-10, user: between 素材 and 动效).

    The panel — the index, its folder watcher and the card-picture workers — is made the first
    time the page shows or someone asks for it (``media_pool_panel.ensure_vault()``)."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.panel = None
        self.setObjectName('libraryPageHost')
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)

    def ensure_panel(self):
        if self.panel is None:
            from .asset_vault_ui import VaultPanel
            self.panel = VaultPanel(self.page, parent=self)
            self.layout_.addWidget(self.panel)
        return self.panel

    def showEvent(self, event):
        super().showEvent(event)
        self.ensure_panel()


# ---------------------------------------------------------------- 调色
class ColorPageHost(QWidget):
    """Creates the grading workspace lazily the first time the page is shown."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.panel = None
        self.setObjectName('colorPageHost')
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(0, 0, 0, 0)

    def ensure_panel(self):
        if self.panel is None:
            from .color_grading_ui import GradingPanel
            existing = getattr(self.page, '_color_panel', None)
            # Made inside the page: moved into it afterwards, every control was styled a second time.
            panel = existing if existing is not None else GradingPanel(self.page, self)
            if panel.parent() is not self:
                panel.setParent(self)
                panel.setWindowFlags(Qt.WindowType.Widget)     # never a separate top-level window
            panel.setMinimumSize(0, 0)
            self.page._color_panel = panel
            self.layout_.addWidget(panel)
            panel.show()
            self.panel = panel
        elif self.panel.isHidden():
            self.panel.show()  # someone hid it (e.g. a closed fallback window); the page always shows it
        return self.panel

    def showEvent(self, event):
        super().showEvent(event)
        self.ensure_panel()


def show_color_page(page):
    show_tool_panel(page, 'color')
    return page.color_page.ensure_panel()


# ---------------------------------------------------------------- 关键帧
# keyframe_panel_page.KeyframePanel is a section of the 视频 page (2026-12-04):
# the transform rows carry their own keyframe buttons, and this section below
# them lists every keyed value of the clip (变换, 蒙版, 效果) on one time strip.
def show_keyframe_section(page):
    """Open 视频 with the keyframe section unfolded and scrolled into view."""
    show_tool_panel(page, 'video')
    card, panel = getattr(page, 'video_keyframe_card', None), page.keyframe_page
    if card is not None:
        card.set_expanded(True)
        from PySide6.QtWidgets import QScrollArea
        area = card.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            QTimer.singleShot(0, lambda: area.ensureWidgetVisible(card, 0, 12))
    return panel


def _after_transform(page, layout):
    """Place below 变换 and 裁剪, the two cards every picture starts with."""
    cards = getattr(page, 'layer_cards', None)
    last = cards.crop_card if cards is not None else getattr(page, 'video_motion_card', None)
    return layout.indexOf(last) + 1 if last is not None else 0


def embed_keyframe_section(page):
    from ..design.soft_widgets import FoldCard
    from .keyframe_panel_page import KeyframePanel
    page.keyframe_page = page.video_keyframe_editor = KeyframePanel(page)
    # 2026-12-05: the 变换 list shows the transform keys; this section lists 蒙版 / 效果 keys.
    page.keyframe_page.hide_motion_rows()
    ease = getattr(page, 'video_ease_editor', None)
    if ease is not None:
        page.keyframe_page.selector.currentIndexChanged.connect(lambda *_: ease.refresh())
    card = FoldCard("蒙版与效果关键帧", expanded=False)
    card.setProperty("summaryWhenOpen", True)
    card.body_layout.addWidget(page.keyframe_page)
    page.video_keyframe_card = card
    layout = page.video_clip_controls.layout()
    layout.insertWidget(_after_transform(page, layout), card)


# ---------------------------------------------------------------- build
def append_pages(page, wrap):
    """Append 蒙版 / 调色 / 素材库 after the original six pages.

    ``wrap`` turns a page widget into a scrolling tab body (the workspace's
    ``_scroll_context_panel``).
    """
    page.mask_page = MaskPageHost(page)
    # 2026-12-06 (user): the 蒙版 page is withdrawn; its index stays (an empty page) and the masks
    # are a card of 视频, with 绿幕抠像 beside it. 默认转场 stays with the transitions.
    page.mask_tab_index = page.context_drawer.addTab(QWidget(), PAGE_TITLES['mask'])
    from ..design.soft_widgets import FoldCard
    mask_card = page.video_mask_card = FoldCard('对象蒙版', expanded=True)
    mask_card.setProperty('summaryWhenOpen', True)
    # 2026-12-08 (draft C): each mask is a card of its own, so this section is not one: its title and
    # the masks' cards sit straight on the page, as wide as 绿幕抠像 below.
    mask_card.setProperty('softCard', False)
    mask_card.layout().setContentsMargins(2, 6, 2, 6)
    mask_card.body_layout.addWidget(page.mask_page)
    clip_layout = page.video_clip_controls.layout()
    at = _after_transform(page, clip_layout)
    clip_layout.insertWidget(at, mask_card)
    chroma = getattr(page, 'video_chroma_card', None)
    if chroma is not None:
        clip_layout.insertWidget(at + 1, chroma)
    legacy = getattr(page, 'redaction_card', None)
    if legacy is not None:
        page.mask_page.add_section(legacy)
    defaults, motion = getattr(page, 'default_transition_card', None), getattr(page, 'motion_page', None)
    if defaults is not None and motion is not None:
        motion.set_transition_footer(defaults)
    page.color_page = ColorPageHost(page)
    page.color_tab_index = page.context_drawer.addTab(page.color_page, PAGE_TITLES['color'])
    page.library_page = LibraryPageHost(page)
    page.library_tab_index = page.context_drawer.addTab(page.library_page, PAGE_TITLES['library'])
    embed_keyframe_section(page)
    page.keyframe_tab_index = page.video_transform_tab_index
    assert (page.mask_tab_index, page.color_tab_index, page.library_tab_index) == (6, 7, 8)
    page.show_tool_panel = lambda page_id: show_tool_panel(page, page_id)
    previous = {'index': page.context_drawer.currentIndex()}

    def changed(index):
        if index in (page.video_transform_tab_index, page.mask_tab_index, page.color_tab_index):
            page._video_context_index = index
        sync_mask_mode(page, index, previous['index'])
        if index == page.mask_tab_index and getattr(page, '_redaction', None) is not None:
            page._redaction.refresh(sync=False)
        previous['index'] = index
    page.context_drawer.currentChanged.connect(changed)
