"""Term Library presentation widgets and models."""

from __future__ import annotations

import json
from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QSizePolicy,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .glossary_learning import GlossaryLearningStore
from .i18n import current_language, translate
from .main_ui_branding import _icon
from .main_ui_helpers import GUI_PROFILE_ENABLED
from .main_ui_popup import FramelessPopupCombo
from .main_ui_smart_glossary import SmartGlossaryDialog
from .ui_theme import (
    BACKGROUND as IVORY,
    BORDER as LINE,
    GREEN,
    GREEN_SUBTLE,
    MUTED,
    SURFACE,
)
from .ui_widgets import AnimatedButton


def _sheet_theme():
    """Theme tokens for on-demand sheets/toasts created outside the QSS pipeline."""

    from .theme_manager import theme_definition, theme_key

    return theme_definition(theme_key())


def term_library_game_names(legacy, current_game: str = "") -> list[str]:
    """Build the independent term-library game index in useful display order."""
    canonical = legacy.canonicalize_runtime_game_name
    identity = legacy.runtime_game_identity
    candidates = [canonical(current_game)]
    candidates.extend(getattr(legacy, "BUILTIN_GAME_PROFILES", ()))
    profiles = getattr(legacy, "load_game_profiles", lambda: {})()
    if isinstance(profiles, dict):
        candidates.extend(profiles.keys())
    candidates.extend(legacy.load_runtime_game_history())
    learned_payload = getattr(
        legacy, "load_learned_term_payload", lambda: {"games": {}}
    )()
    learned_games = (
        learned_payload.get("games", {}) if isinstance(learned_payload, dict) else {}
    )
    if isinstance(learned_games, dict):
        for entry in learned_games.values():
            if isinstance(entry, dict):
                candidates.append(entry.get("game", ""))

    result = []
    seen = set()
    for value in candidates:
        game_name = canonical(str(value or ""))
        game_key = identity(game_name)
        hidden = getattr(
            legacy, "is_runtime_game_profile_hidden", lambda _name: False
        )(game_name)
        if game_name and game_key and game_key not in seen and not hidden:
            result.append(game_name)
            seen.add(game_key)
    return result


class TermGameListRow(QFrame):
    """Two-level glossary nav row: strong name, quiet count."""

    clicked = Signal()

    def __init__(
        self,
        name: str,
        count: int,
        content_type: str,
        reference_count: int = 0,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("termGameRow")
        self.setProperty("selected", False)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 7, 9, 7)
        layout.setSpacing(8)
        self.icon_label = QLabel()
        self.icon_label.setObjectName("termGameRowIcon")
        self.icon_label.setPixmap(_icon("fa5s.book", GREEN).pixmap(QSize(18, 18)))
        self.icon_label.setFixedSize(24, 24)
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon_label, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.name_label = QLabel(name)
        self.name_label.setObjectName("termGameRowName")
        self.name_label.setWordWrap(True)
        self.name_label.setMaximumHeight(34)
        self.name_label.setToolTip(name)
        self.count_label = QLabel()
        self.count_label.setObjectName("termGameRowCount")
        meta = QHBoxLayout()
        meta.setSpacing(5)
        meta.addWidget(self.count_label)
        meta.addStretch(1)
        text.addWidget(self.name_label)
        text.addLayout(meta)
        layout.addLayout(text, 1)
        for child in (self.icon_label, self.name_label, self.count_label):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_content(name, count, content_type, reference_count)

    def update_content(
        self, name: str, count: int, content_type: str, reference_count: int = 0
    ):
        self.name_label.setText(name)
        self.name_label.setToolTip(name)
        self.count_label.setText(
            f"{count} confirmed · {reference_count} references"
            if current_language() == "en"
            else f"{count} 已确认 · {reference_count} 参考"
        )

    def set_selected(self, selected: bool):
        self.setProperty("selected", bool(selected))
        self.style().unpolish(self)
        self.style().polish(self)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


# P0-5: Lightweight model + delegate for 650-row term table.
# No per-row QWidget creation (no setCellWidget for chips or action buttons).
# Category is painted; actions handled via clicked -> edit (bulk delete via toolbar).
class _TermMappingsModel(QAbstractTableModel):
    HEADERS = ["术语 / 纠错", "分类", "来源", "操作"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []  # term_text, category, origin, raw, source, target
        self._language = current_language()

    def set_language(self, language: str):
        language = str(language or "zh")
        if language == self._language:
            return False
        self._language = language
        self.headerDataChanged.emit(
            Qt.Orientation.Horizontal, 0, len(self.HEADERS) - 1
        )
        if self._rows:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(len(self._rows) - 1, self.columnCount() - 1),
                [Qt.ItemDataRole.DisplayRole],
            )
        return True

    def set_data(self, items: list[dict]):
        self.beginResetModel()
        self._rows = list(items) if items else []
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 4

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.HEADERS):
                return translate(self.HEADERS[section], self._language)
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        r = self._rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return r.get("term_text", "")
            if col == 1:
                return translate(r.get("category", "其他"), self._language)
            if col == 2:
                return translate(r.get("origin", ""), self._language)
            if col == 3:
                return "Edit  Delete" if self._language == "en" else "编辑  删除"
            return ""
        if role == Qt.ItemDataRole.UserRole:
            return r.get("raw", {})
        if role == Qt.ItemDataRole.UserRole + 1:
            return (r.get("source"), r.get("target"))
        return None

    def data_for_row(self, row: int):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None


class _CategoryPillDelegate(QStyledItemDelegate):
    """Paint a compact category pill without creating a QWidget per row."""

    def paint(self, painter, option, index):
        painter.save()
        text = str(
            index.data(Qt.ItemDataRole.DisplayRole)
            or translate("其他", current_language())
        )
        bg = QColor("#e6f0df")
        fg = QColor("#4a7040")
        br = QColor("#d4e1cf")
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(GREEN_SUBTLE))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, QColor("#f3f7ef"))
        painter.setFont(option.font)
        fm = painter.fontMetrics()
        pill_width = min(option.rect.width() - 12, max(46, fm.horizontalAdvance(text) + 20))
        pill_height = min(22, max(18, option.rect.height() - 8))
        r = QRect(
            option.rect.x() + (option.rect.width() - pill_width) // 2,
            option.rect.y() + (option.rect.height() - pill_height) // 2,
            pill_width,
            pill_height,
        )
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(bg)
        painter.setPen(QPen(br, 1))
        painter.drawRoundedRect(r, pill_height // 2, pill_height // 2)
        painter.setPen(fg)
        tw = fm.horizontalAdvance(text)
        tx = r.x() + max(0, (r.width() - tw) // 2)
        ty = r.y() + (r.height() + fm.ascent() - fm.descent()) // 2 - 1
        painter.drawText(tx, ty, text)
        painter.restore()

    def sizeHint(self, option, index):
        text = str(
            index.data(Qt.ItemDataRole.DisplayRole)
            or translate("其他", current_language())
        )
        return QSize(max(72, option.fontMetrics.horizontalAdvance(text) + 32), 34)


class TermLibraryDialog(QWidget):
    """术语库与学习记录（C 轮重排）。

    Hosted inside MainWindow ModalHost (no new native top-level window).
    Card chrome (title + X + backdrop + Esc) is provided by the host.
    Dialog card shows at final size immediately; only backdrop fades.
    """

    def __init__(
        self,
        owner: "MainWindow",
        container: QWidget | None = None,
        *,
        page_mode: bool = False,
    ):
        parent = container if container is not None else owner
        super().__init__(parent)
        self.setObjectName("termLibraryRoot")
        self.owner = owner
        self.legacy = owner.legacy
        self.page_mode = bool(page_mode)
        self._search_visible = False
        self._builtin_expanded = False
        # No window flags here — we are a content card inside the overlay host.
        # The host provides consistent title/X/backdrop/Esc behavior.

        def canonical(value):
            return self.legacy.canonicalize_runtime_game_name(str(value or ""))

        def game_identity(value):
            return self.legacy.runtime_game_identity(canonical(value))

        self._canonical = canonical
        self._game_identity = game_identity
        self.state = {"game": "", "mappings": [], "builtin_names": [], "loaded": []}
        # P0 perf: in-memory cache so switching between games (e.g. 原神 <-> 异环) is instant after first load.
        # 650 rows should switch in <200ms when cached. We still pay the first load cost once per game.
        self._mappings_cache: dict[str, list] = {}
        self._builtin_cache: dict[str, tuple] = {}
        self._builtin_entry_cache: dict[str, list[dict[str, str]]] = {}
        self._learning_store = GlossaryLearningStore()
        getattr(self.legacy, "migrate_user_verified_profile_terms", lambda: 0)()
        # P0 perf: build skeleton fast; do NOT load per-game mappings/builtins or select synchronously.
        # Heavy work (learned_mappings_for_game + builtin_for_game for 650-term sets) is deferred after show().
        games = term_library_game_names(self.legacy, self.game_box_text())
        profiles = getattr(self.legacy, "load_game_profiles", lambda: {})()
        self.profile_game_ids = {
            game_identity(name)
            for name in profiles
            if game_identity(name)
        }
        self.protected_game_ids = {
            game_identity(name)
            for name, profile in profiles.items()
            if game_identity(name) and (
                bool(profile.get("lexicons"))
                or bool(getattr(
                    self.legacy,
                    "builtin_reference_terms_for_game",
                    lambda _name: [],
                )(name))
            )
        }
        self._build(games)
        # Do not setCurrentRow(0) here — that triggers sync heavy refresh_current_game.
        # After show(), the owner will kick refresh on next tick. If no games, just enable editor focus later.
        if not self.game_list.count():
            # Still allow manual focus on editor for empty state; no heavy load yet.
            QTimer.singleShot(0, lambda: self.term_editor.setFocus() if hasattr(self, "term_editor") else None)

    # ------------------------------------------------------------ helpers

    def game_box_text(self) -> str:
        return self.owner.game_box.currentText()

    def builtin_for_game(self, game_name):
        saved = self.legacy.RUNTIME_GAME_NAME
        self.legacy.RUNTIME_GAME_NAME = game_name
        try:
            names, loaded = self.legacy.load_active_game_lexicon_names()
            profile_terms = getattr(
                self.legacy,
                "builtin_reference_terms_for_game",
                lambda _name: [],
            )(game_name)
            names = list(dict.fromkeys([*names, *profile_terms]))
            if profile_terms:
                loaded = [
                    *loaded,
                    ("profile", len(profile_terms), len(set(profile_terms))),
                ]
            return names, loaded
        finally:
            self.legacy.RUNTIME_GAME_NAME = saved

    def _reference_entries_for_game(self, game_name):
        if game_name in self._builtin_entry_cache:
            return self._builtin_entry_cache[game_name]
        names = set(self._builtin_cache.get(game_name, ([], []))[0])
        category_labels = {"skill": "技能", "spirit": "角色"}
        entries: dict[str, dict[str, str]] = {}
        saved = self.legacy.RUNTIME_GAME_NAME
        self.legacy.RUNTIME_GAME_NAME = game_name
        try:
            for path in getattr(self.legacy, "active_profile_lexicon_paths", lambda: [])():
                try:
                    payload = json.loads(Path(path).read_text(encoding="utf-8-sig"))
                except (OSError, ValueError, TypeError):
                    continue
                raw_category = str(payload.get("category") or "其他")
                category = category_labels.get(raw_category.casefold(), raw_category)
                source = str(payload.get("attribution") or Path(path).name)
                for item in payload.get("entries", []):
                    if not isinstance(item, dict):
                        continue
                    name = str(item.get("name") or "").strip()
                    if name and name in names:
                        entries.setdefault(name, {"name": name, "category": category, "source": source})
        finally:
            self.legacy.RUNTIME_GAME_NAME = saved
        for name in names:
            entries.setdefault(name, {"name": name, "category": "其他", "source": "内置资料"})
        result = list(entries.values())
        self._builtin_entry_cache[game_name] = result
        return result

    @staticmethod
    def parse_term(value):
        source = target = value.strip()
        for separator in ("→", "->", "=>", "\t"):
            if separator in value:
                source, target = (part.strip() for part in value.split(separator, 1))
                break
        return source, target

    def _type_labels(self):
        labels = {
            "game": "游戏", "event": "活动", "series": "系列",
            "creator": "创作者", "other": "其它内容",
        }
        return {key: translate(value, current_language()) for key, value in labels.items()}

    def _focus_new_game(self):
        self.game_input.setFocus()
        self.game_input.selectAll()

    def _toggle_game_search(self):
        visible = self.game_search.isHidden()
        self.game_search.setVisible(visible)
        if visible:
            self.game_search.setFocus()
            self.game_search.selectAll()

    # ------------------------------------------------------------ build

    def _build(self, games):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(8)

        # C1 Header：标题 + 计数 badge + 一句副文案 + [?] + 🔍
        heading = QHBoxLayout()
        heading_text = QVBoxLayout()
        heading_text.setSpacing(2)
        title_row = QHBoxLayout()
        title = QLabel("术语库")
        title.setObjectName("termLibraryTitle")
        title_row.addWidget(title)
        self.library_badge = QLabel()
        self.library_badge.setObjectName("termLibraryBadge")
        title_row.addWidget(self.library_badge)
        title_row.addStretch(1)
        heading_text.addLayout(title_row)
        intro = QLabel("让角色名、技能和游戏专名更容易识别正确。")
        intro.setObjectName("muted")
        heading_text.addWidget(intro)
        # P0: show skeleton immediately; heavy list population happens after show() via refresh_current_game / timers.
        heading.addLayout(heading_text, 1)
        self.help_button = AnimatedButton("?")
        self.help_button.setObjectName("flat")
        self.help_button.setFixedSize(30, 30)
        self.help_button.setToolTip(
            "已确认/学习映射会参与纠错；内置词库只提供弱候选，不会仅凭名字相似强制改字。"
        )
        self.help_button.clicked.connect(
            lambda: QMessageBox.information(
                self,
                "术语库说明",
                "已确认/学习映射会参与纠错；内置词库只提供弱候选，"
                "不会仅凭名字相似强制改字。\n\n"
                "专名 → 专名：拼写候选，只有读音和上下文支持时才修正；\n"
                "常见错词 → 正确词：保存明确纠错关系。",
            )
        )
        heading.addWidget(self.help_button)
        self.search_toggle = AnimatedButton("")
        self.search_toggle.setObjectName("flat")
        self.search_toggle.setIcon(_icon("fa5s.search"))
        self.search_toggle.setFixedSize(30, 30)
        self.search_toggle.setToolTip("搜索术语")
        self.search_toggle.clicked.connect(self._toggle_search)
        heading.addWidget(self.search_toggle)
        layout.addLayout(heading)

        # C2 顶部 toolbar：创建游戏 + 删除当前游戏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.content_type = FramelessPopupCombo()
        for label, value in (
            ("游戏", "game"),
            ("活动 / 嘉年华", "event"),
            ("系列 / IP", "series"),
            ("主播 / 创作者", "creator"),
            ("其它内容", "other"),
        ):
            self.content_type.addItem(label, value)
        self.content_type.setMaximumWidth(180)  # soft cap; allow CN text to breathe
        toolbar.addWidget(self.content_type)
        self.game_input = QLineEdit()
        self.game_input.setPlaceholderText("输入游戏 / 内容名称")
        self.game_input.returnPressed.connect(self.create_game)
        toolbar.addWidget(self.game_input, 1)
        self.add_game_button = AnimatedButton("")
        self.add_game_button.setObjectName("outline")
        self.add_game_button.setIcon(_icon("fa5s.plus", GREEN))
        self.add_game_button.setToolTip("创建该游戏 / 内容的术语库")
        self.add_game_button.clicked.connect(self.create_game)
        toolbar.addWidget(self.add_game_button)
        layout.addLayout(toolbar)
        # 术语搜索（默认折叠，🔍 展开）
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索术语、错词、正确写法或来源…")
        self.search.setClearButtonEnabled(True)
        self.search.hide()
        self.search.textChanged.connect(self.apply_filter)
        layout.addWidget(self.search)

        body = QHBoxLayout()
        body.setSpacing(12)

        # C3 左栏：左列相对固定，右侧自适应增长（P0 responsive）。用 min/max + Preferred 取代硬 setFixed* 以支持窗口自由缩放。
        # Restore classic two-pane visual with clear separation (sidebar list + main content card area).
        sidebar = QFrame()
        sidebar.setObjectName("termLibrarySidebar")
        sidebar.setMinimumWidth(210)
        sidebar.setMaximumWidth(260)
        sidebar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.library_sidebar = sidebar
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(10, 10, 10, 10)
        sidebar_layout.setSpacing(6)
        sidebar_head = QHBoxLayout()
        sidebar_head.setSpacing(4)
        games_title = QLabel("我的词库")
        games_title.setObjectName("termLibrarySectionTitle")
        sidebar_head.addWidget(games_title, 1)
        self.sidebar_new_button = AnimatedButton("新建")
        self.sidebar_new_button.setObjectName("flat")
        self.sidebar_new_button.setIcon(_icon("fa5s.plus", GREEN))
        self.sidebar_new_button.setToolTip("新建游戏 / 内容词库")
        self.sidebar_new_button.clicked.connect(self._focus_new_game)
        sidebar_head.addWidget(self.sidebar_new_button)
        self.sidebar_search_button = AnimatedButton("")
        self.sidebar_search_button.setObjectName("flat")
        self.sidebar_search_button.setIcon(_icon("fa5s.search", MUTED))
        self.sidebar_search_button.setFixedSize(28, 28)
        self.sidebar_search_button.setToolTip("搜索我的词库")
        self.sidebar_search_button.clicked.connect(self._toggle_game_search)
        sidebar_head.addWidget(self.sidebar_search_button)
        sidebar_layout.addLayout(sidebar_head)
        self.game_search = QLineEdit()
        self.game_search.setPlaceholderText("搜索游戏…")
        self.game_search.setClearButtonEnabled(True)
        self.game_search.hide()
        self.game_search.textChanged.connect(self._filter_games)
        sidebar_layout.addWidget(self.game_search)
        self.game_list = QListWidget()
        self.game_list.setObjectName("termGameList")
        self.game_list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.game_list.currentItemChanged.connect(self.select_game)
        sidebar_layout.addWidget(self.game_list, 1)
        self.sidebar_sync = QLabel("官方词库已同步")
        self.sidebar_sync.setObjectName("termSidebarSync")
        self.sidebar_sync.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sidebar_layout.addWidget(self.sidebar_sync)
        body.addWidget(sidebar)

        # 右侧内容区：包一个视觉 Card 容器，恢复旧参考的清晰边界和层级。
        content = QFrame()
        content.setObjectName("termLibraryContent")
        self.library_content = content
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        content_header = QFrame()
        content_header.setObjectName("termLibraryContentHeader")
        content_header_layout = QVBoxLayout(content_header)
        content_header_layout.setContentsMargins(16, 11, 16, 11)
        content_header_layout.setSpacing(9)

        selected_row = QHBoxLayout()
        self.selected_title = QLabel("请选择游戏")
        self.selected_title.setObjectName("termGameTitle")
        selected_row.addWidget(self.selected_title, 1)
        self.selected_stats = QLabel()
        self.selected_stats.setObjectName("termLibraryBadge")
        self.selected_stats.setText(translate("尚未选择", current_language()))
        selected_row.addWidget(self.selected_stats)
        self.official_stats = QLabel("0 条参考")
        self.official_stats.setObjectName("statusBadgeMuted")
        selected_row.addWidget(self.official_stats)
        self.delete_game_button = AnimatedButton("")
        self.delete_game_button.setObjectName("flat")
        self.delete_game_button.setIcon(
            qta.icon("fa5s.trash-alt", color="#8a5a4c", color_disabled="#8a5a4c")
        )
        self.delete_game_button.setToolTip("删除当前游戏及其术语")
        self.delete_game_button.setEnabled(False)
        self.delete_game_button.setFixedSize(30, 30)
        self.delete_game_button.clicked.connect(self.delete_current_game)
        selected_row.addWidget(self.delete_game_button)
        content_header_layout.addLayout(selected_row)

        # C4 添加术语：右侧第一个输入
        quick_add_panel = QFrame()
        quick_add_panel.setObjectName("termQuickAdd")
        quick_add = QVBoxLayout(quick_add_panel)
        quick_add.setContentsMargins(10, 7, 8, 7)
        quick_add.setSpacing(5)
        quick_add_title = QLabel("添加术语")
        quick_add_title.setObjectName("termQuickAddTitle")
        quick_add.addWidget(quick_add_title)
        quick_add_row = QHBoxLayout()
        quick_add_row.setSpacing(7)
        self.term_editor = QLineEdit()
        self.term_editor.setPlaceholderText("专名，或 错词 → 正确词")
        self.term_editor.returnPressed.connect(self.add_single_term)
        quick_add_row.addWidget(self.term_editor, 1)
        self.term_category = FramelessPopupCombo()
        for category in ("角色", "Boss", "物品", "方块", "阵营", "地点", "模型", "人物", "事件", "其他"):
            self.term_category.addItem(category, category)
        self.term_category.setMaximumWidth(140)  # soft; CN labels must not truncate
        quick_add_row.addWidget(self.term_category)
        self.add_term_button = AnimatedButton("添加术语")
        self.add_term_button.setIcon(_icon("fa5s.plus"))
        self.add_term_button.clicked.connect(self.add_single_term)
        quick_add_row.addWidget(self.add_term_button)
        quick_add.addLayout(quick_add_row)
        content_header_layout.addWidget(quick_add_panel)
        content_layout.addWidget(content_header)

        content_body = QWidget()
        content_body.setObjectName("termLibraryBody")
        content_body_layout = QVBoxLayout(content_body)
        content_body_layout.setContentsMargins(16, 10, 16, 10)
        content_body_layout.setSpacing(8)

        term_tools = QHBoxLayout()
        self.term_tools_layout = term_tools
        term_tools.setSpacing(6)
        self.smart_build_button = AnimatedButton("智能建词")
        self.smart_build_button.setObjectName("outline")
        self.smart_build_button.setIcon(_icon("fa5s.magic", GREEN))
        self.smart_build_button.clicked.connect(self.open_smart_build)
        term_tools.addWidget(self.smart_build_button)
        self.import_terms = AnimatedButton("批量导入")
        self.import_terms.setIcon(_icon("fa5s.file-import"))
        self.import_terms.clicked.connect(self.show_import_dialog)
        term_tools.addWidget(self.import_terms)
        term_tools.addStretch(1)
        self.current_search_button = AnimatedButton("搜索当前词库")
        self.current_search_button.setObjectName("outline")
        self.current_search_button.setIcon(_icon("fa5s.search", MUTED))
        self.current_search_button.clicked.connect(self._toggle_search)
        term_tools.addWidget(self.current_search_button)
        content_body_layout.addLayout(term_tools)

        self.learning_panel = QFrame()
        self.learning_panel.setObjectName("termLearningSuggestions")
        self.learning_panel.setMinimumHeight(92)
        learning_layout = QVBoxLayout(self.learning_panel)
        learning_layout.setContentsMargins(10, 9, 10, 9)
        learning_layout.setSpacing(7)
        learning_head = QHBoxLayout()
        self.learning_title = QLabel("待学习")
        self.learning_title.setObjectName("termLearnedTitle")
        learning_head.addWidget(self.learning_title, 1)
        self.learning_count = QLabel()
        self.learning_count.setObjectName("statusBadgeMuted")
        learning_head.addWidget(self.learning_count)
        learning_layout.addLayout(learning_head)
        self.learning_list = QListWidget()
        self.learning_list.setObjectName("termLearningList")
        self.learning_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.learning_list.setFixedHeight(40)
        learning_actions = QHBoxLayout()
        learning_actions.addWidget(self.learning_list, 1)
        self.learning_accept_project = AnimatedButton("加入项目词库")
        self.learning_accept_project.setObjectName("outline")
        self.learning_accept_project.setToolTip("批量接受所选建议并加入当前项目关联词库")
        self.learning_accept_project.clicked.connect(lambda: self._accept_learning_suggestions("project"))
        learning_actions.addWidget(self.learning_accept_project)
        self.learning_accept_profile = AnimatedButton("加入 Profile 词库")
        self.learning_accept_profile.setObjectName("outline")
        self.learning_accept_profile.setToolTip("批量接受所选建议并加入当前 Profile 使用的词库")
        self.learning_accept_profile.clicked.connect(lambda: self._accept_learning_suggestions("profile"))
        learning_actions.addWidget(self.learning_accept_profile)
        self.learning_ignore = AnimatedButton("忽略")
        self.learning_ignore.setObjectName("flat")
        self.learning_ignore.clicked.connect(self._ignore_learning_suggestions)
        learning_actions.addWidget(self.learning_ignore)
        learning_layout.addLayout(learning_actions)
        content_body_layout.addWidget(self.learning_panel)

        # 已确认术语 — P0-5: QTableView + model + delegate (no per-row QWidget for 650 rows)
        self.learned_title = QLabel("已确认术语")
        self.learned_title.setObjectName("termLearnedTitle")
        content_body_layout.addWidget(self.learned_title)
        self.listing = QTableView()
        self.listing.setObjectName("termMappingTable")
        self._term_model = _TermMappingsModel(self)
        self.listing.setModel(self._term_model)
        self.listing.setItemDelegateForColumn(1, _CategoryPillDelegate(self.listing))
        self.listing.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.listing.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.listing.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.listing.setShowGrid(False)
        self.listing.verticalHeader().hide()
        # Double-click row to edit (no per-cell editors)
        self.listing.doubleClicked.connect(self._on_table_double_click)
        # Click on "操作" column (col 3) triggers edit (no per-row QWidgets).
        self.listing.clicked.connect(self._on_table_clicked)
        header = self.listing.horizontalHeader()
        # Term stretches; category fixed wide enough for full "其他/角色/Boss"
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(48)
        header.setFixedHeight(38)
        self.listing.setColumnWidth(1, 86)   # P0-5: >=72-88px guarantees full "其他/角色/Boss/物品/技能/阵营/地点"
        self.listing.setColumnWidth(3, 110)
        # Reasonable row height so it doesn't look collapsed (QTableView has no per-row setRowHeight on model rows easily; use vertical header default + stylesheet hint)
        self.listing.verticalHeader().setDefaultSectionSize(36)
        # Selection change still drives toolbar enablement
        try:
            self.listing.selectionModel().selectionChanged.connect(self.update_remove_action)
        except Exception:
            pass
        content_body_layout.addWidget(self.listing, 3)
        # 空态：不画大空白列表，换成居中的引导（含智能建词入口）
        self.listing_empty = QWidget()
        self.listing_empty.setObjectName("termMappingEmpty")
        empty_layout = QVBoxLayout(self.listing_empty)
        empty_layout.setContentsMargins(12, 24, 12, 24)
        empty_layout.setSpacing(6)
        empty_layout.addStretch(1)
        self.listing_empty_title = QLabel("让识别更懂你的游戏")
        self.listing_empty_title.setObjectName("termEmptyTitle")
        self.listing_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.listing_empty_title)
        self.listing_empty_label = QLabel("加入角色名、地点和专有词，可以减少同音词误识别。")
        self.listing_empty_label.setObjectName("termEmptyHint")
        self.listing_empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.listing_empty_label.setWordWrap(True)
        empty_layout.addWidget(self.listing_empty_label)
        empty_actions = QHBoxLayout()
        empty_actions.addStretch(1)
        self.listing_empty_build = AnimatedButton("新建词库")
        self.listing_empty_build.setObjectName("outline")
        self.listing_empty_build.setIcon(_icon("fa5s.plus", GREEN))
        self.listing_empty_build.clicked.connect(self._focus_new_game)
        empty_actions.addWidget(self.listing_empty_build)
        self.listing_empty_import = AnimatedButton("导入词库")
        self.listing_empty_import.setObjectName("outline")
        self.listing_empty_import.setIcon(_icon("fa5s.file-import", GREEN))
        self.listing_empty_import.clicked.connect(self.show_import_dialog)
        empty_actions.addWidget(self.listing_empty_import)
        empty_actions.addStretch(1)
        empty_layout.addLayout(empty_actions)
        empty_layout.addStretch(1)
        self.listing_empty.hide()
        content_body_layout.addWidget(self.listing_empty, 3)

        # C6 内置参考：默认折叠
        self.builtin_toggle = AnimatedButton("内置参考")
        self.builtin_toggle.setObjectName("linkButton")
        self.builtin_toggle.setIcon(_icon("fa5s.chevron-right"))
        self.builtin_toggle.setToolTip("内置词库只提供弱候选，点击展开查看")
        self.builtin_toggle.clicked.connect(self._toggle_builtin)
        content_body_layout.addWidget(self.builtin_toggle)
        self.builtin_panel = QFrame()
        self.builtin_panel.setObjectName("termReferencePanel")
        self.builtin_panel.setMinimumHeight(220)
        builtin_panel_layout = QVBoxLayout(self.builtin_panel)
        builtin_panel_layout.setContentsMargins(10, 9, 10, 9)
        builtin_panel_layout.setSpacing(7)
        builtin_tools = QHBoxLayout()
        builtin_tools.setSpacing(6)
        self.builtin_search = QLineEdit()
        self.builtin_search.setPlaceholderText("搜索参考条目…")
        self.builtin_search.setClearButtonEnabled(True)
        self.builtin_search.textChanged.connect(self.refresh_builtin)
        builtin_tools.addWidget(self.builtin_search, 1)
        self.builtin_category = FramelessPopupCombo()
        self.builtin_category.addItem("全部分类", "")
        self.builtin_category.setMinimumWidth(110)
        self.builtin_category.currentIndexChanged.connect(self.refresh_builtin)
        builtin_tools.addWidget(self.builtin_category)
        self.builtin_select_category = AnimatedButton("全选当前分类")
        self.builtin_select_category.setObjectName("outline")
        self.builtin_select_category.clicked.connect(self._select_visible_references)
        builtin_tools.addWidget(self.builtin_select_category)
        self.builtin_add_selected = AnimatedButton("加入已确认术语")
        self.builtin_add_selected.setObjectName("outline")
        self.builtin_add_selected.setIcon(_icon("fa5s.plus", GREEN))
        self.builtin_add_selected.clicked.connect(self._add_selected_references)
        builtin_tools.addWidget(self.builtin_add_selected)
        builtin_panel_layout.addLayout(builtin_tools)
        self.builtin_policy = QLabel(
            "启用词库后，参考条目会按本批声音证据筛选为弱候选；不会直接机械替换字幕。"
        )
        self.builtin_policy.setObjectName("termReferencePolicy")
        self.builtin_policy.setWordWrap(True)
        builtin_panel_layout.addWidget(self.builtin_policy)
        self.builtin = QListWidget()
        self.builtin.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.builtin.setMinimumHeight(130)
        self.builtin.hide()
        builtin_panel_layout.addWidget(self.builtin, 1)
        self.builtin_panel.hide()
        content_body_layout.addWidget(self.builtin_panel, 2)
        content_layout.addWidget(content_body, 1)

        # C7 + D1：本批词库状态 + 底部动作行（删除术语与删除游戏分离）
        footer = QFrame()
        footer.setObjectName("termLibraryFooter")
        self.library_footer = footer
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(16, 9, 16, 10)
        footer_layout.setSpacing(7)
        batch_strip = QFrame()
        batch_strip.setObjectName("batchStrip")
        batch_bar = QHBoxLayout(batch_strip)
        batch_bar.setContentsMargins(10, 6, 10, 6)
        batch_bar.setSpacing(8)
        self.batch_status = QLabel()
        self.batch_status.setObjectName("muted")
        batch_bar.addWidget(self.batch_status, 1)
        self.batch_toggle = AnimatedButton("加入本批")
        self.batch_toggle.setObjectName("outline")
        self.batch_toggle.clicked.connect(self.toggle_current_game_in_batch)
        batch_bar.addWidget(self.batch_toggle)
        footer_layout.addWidget(batch_strip)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.remove_terms = AnimatedButton("删除所选术语")
        self.remove_terms.setObjectName("danger")
        self.remove_terms.setIcon(_icon("fa5s.trash-alt"))
        self.remove_terms.setEnabled(False)
        self.remove_terms.clicked.connect(self.remove_selected_terms)
        actions.addWidget(self.remove_terms)
        actions.addStretch(1)
        self.use_game = AnimatedButton("用于本批字幕")
        self.use_game.setObjectName("primary")
        self.use_game.setIcon(_icon("fa5s.check", SURFACE))
        self.use_game.setEnabled(False)
        self.use_game.clicked.connect(self.use_selected_game)
        actions.addWidget(self.use_game)
        if not self.page_mode:
            close = AnimatedButton("关闭")
            close.setObjectName("outline")
            close.clicked.connect(self._close_hosted)
            actions.addWidget(close)
        footer_layout.addLayout(actions)
        content_layout.addWidget(footer)
        body.addWidget(content, 1)
        layout.addLayout(body, 1)

        self.refresh_learning_suggestions()

        for game_name in games:
            self.add_game_item(game_name)
        self.library_badge.setText(
            f"{self.game_list.count()} games"
            if current_language() == "en"
            else f"{self.game_list.count()} 个游戏"
        )

    def _close_hosted(self):
        if self.page_mode:
            self.owner._return_to_settings()
            return
        # Hosted path: traverse all ancestors before using a local fallback.
        containing_dialog = None
        p = self.parentWidget()
        while p:
            request_close = getattr(p, "_request_close", None)
            if callable(request_close):
                try:
                    request_close()
                    return
                except Exception:
                    pass
            if containing_dialog is None and isinstance(p, QDialog):
                containing_dialog = p
            p = p.parentWidget()
        if containing_dialog is not None:
            containing_dialog.reject()
            return
        self.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # P0 Resize: do NOT force fixed width on sidebar; let it keep a comfortable min and let content grow.
        # The sidebar has a reasonable initial fixed in _build; here we only ensure minimums for usability.
        if hasattr(self, "library_sidebar"):
            try:
                self.library_sidebar.setMinimumWidth(210)
            except Exception:
                pass

    # ------------------------------------------------------------ 列表与刷新

    def add_game_item(self, game_name, select=False):
        game_name = self._canonical(game_name)
        identity = self._game_identity(game_name)
        if not game_name or not identity:
            return None
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            if self._game_identity(item.data(Qt.ItemDataRole.UserRole)) == identity:
                item.setText("")
                item.setToolTip(self._game_item_tooltip(game_name))
                row = self.game_list.itemWidget(item)
                if isinstance(row, TermGameListRow):
                    row.update_content(
                        game_name,
                        self._game_term_count(game_name),
                        self._game_type_label(game_name),
                        self._game_reference_count(game_name),
                    )
                if select:
                    self.game_list.setCurrentItem(item)
                return item
        item = QListWidgetItem("")
        item.setData(Qt.ItemDataRole.UserRole, game_name)
        item.setToolTip(self._game_item_tooltip(game_name))
        item.setSizeHint(QSize(0, 58))
        self.game_list.addItem(item)
        row = TermGameListRow(
            game_name,
            self._game_term_count(game_name),
            self._game_type_label(game_name),
            self._game_reference_count(game_name),
            parent=self.game_list,
        )
        row.clicked.connect(lambda target=item: self.game_list.setCurrentItem(target))
        self.game_list.setItemWidget(item, row)
        if select:
            self.game_list.setCurrentItem(item)
        return item

    def _game_term_count(self, game_name):
        mappings = (
            getattr(
                self.legacy,
                "user_confirmed_mappings_for_game",
                self.legacy.learned_mappings_for_game,
            )(game_name)
            if game_name
            else []
        )
        return len(mappings or [])

    def _game_reference_count(self, game_name):
        if not game_name:
            return 0
        if game_name not in self._builtin_cache:
            self._builtin_cache[game_name] = self.builtin_for_game(game_name)
        return len(self._builtin_cache[game_name][0])

    def _game_type_label(self, game_name):
        content_type = getattr(
            self.legacy, "learned_content_type", lambda _name: "game"
        )(game_name)
        return self._type_labels().get(content_type, translate("其它内容", current_language()))

    def _game_item_text(self, game_name):
        return str(game_name)

    def _game_item_tooltip(self, game_name):
        type_labels = self._type_labels()
        current_type = getattr(self.legacy, "learned_content_type", lambda _name: "game")(game_name)
        return (
            f"类型：{type_labels.get(current_type, '其它内容')}\n"
            f"已确认术语 {self._game_term_count(game_name)} 条\n"
            f"查看《{game_name}》的已学习术语与内置词库"
        )

    def _refresh_game_item_counts(self):
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            name = str(item.data(Qt.ItemDataRole.UserRole) or "")
            if not name:
                continue
            item.setText("")
            item.setToolTip(self._game_item_tooltip(name))
            row = self.game_list.itemWidget(item)
            if isinstance(row, TermGameListRow):
                row.update_content(
                    name,
                    self._game_term_count(name),
                    self._game_type_label(name),
                    self._game_reference_count(name),
                )

    def _filter_games(self, text=""):
        query = text.strip().casefold()
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            name = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
            item.setHidden(bool(query) and query not in name.casefold())

    @staticmethod
    def _mapping_origin(item: dict) -> str:
        explicit = str(item.get("origin") or "").strip()
        if explicit:
            return explicit
        verification = str(item.get("verification") or "")
        sources = " ".join(map(str, item.get("sources", ())))
        if verification == "web_official" or "official" in sources.casefold():
            return "官方"
        if verification.startswith("ai_"):
            return "AI 学习"
        if verification == "user_manual":
            return "手动"
        if item.get("confirmed"):
            return "用户确认"
        if verification or sources:
            return "AI 学习"
        return "手动"

    @staticmethod
    def _mapping_category(item: dict) -> str:
        from twobyteasr.ui_widgets import category_label

        return category_label(str(item.get("category") or "其他").strip())

    def refresh_learned(self):
        """P0-5: populate QTableView model only. No per-row QWidget creation.
        This keeps 650-row switches cheap (paint only)."""
        import time as _t
        _t_rows0 = _t.perf_counter()
        game_name = self.state["game"]
        # state["mappings"] already populated by refresh_current_game (cached or disk)
        self._term_model.set_language(current_language())
        query = self.search.text().strip().lower()
        items_for_model = []
        for item in (self.state.get("mappings") or []):
            source = str(item.get("from", ""))
            target = str(item.get("to", ""))
            reason = str(item.get("reason", ""))
            sources = " / ".join(map(str, item.get("sources", ())))
            category = self._mapping_category(item)
            origin = self._mapping_origin(item)
            searchable = f"{source} {target} {reason} {sources} {category} {origin}".lower()
            if query and query not in searchable:
                continue
            term_text = target if source == target else f"{source} → {target}"
            items_for_model.append({
                "term_text": term_text,
                "category": category,
                "origin": origin,
                "raw": dict(item),
                "source": source,
                "target": target,
            })
        # Set model data (this is "row creation" cost now — just list of dicts + reset)
        _t_model0 = _t.perf_counter()
        self._term_model.set_data(items_for_model)
        _t_model1 = _t.perf_counter()
        # Update title/count
        if current_language() == "en":
            learned = f"Confirmed terms · {len(self.state.get('mappings', []))} total"
            if query:
                learned += f" · showing {len(items_for_model)}"
        else:
            learned = (
                f"已确认术语 · 共 {len(self.state.get('mappings', []))} 条"
                + (f"，当前显示 {len(items_for_model)} 条" if query else "")
            )
        self.learned_title.setText(learned)
        has_rows = len(items_for_model) > 0
        self.listing.setVisible(has_rows)
        self.listing_empty.setVisible(not has_rows)
        _t_rows1 = _t.perf_counter()
        try:
            if GUI_PROFILE_ENABLED:
                print(f"[perf] Term rows model_set ~{int((_t_model1-_t_model0)*1000)}ms  total_refresh_learned ~{int((_t_rows1-_t_rows0)*1000)}ms  shown={len(items_for_model)}")
        except Exception:
            pass

    def refresh_learning_suggestions(self):
        pending = self._learning_store.pending()
        game_name = str(self.state.get("game", "") or "")
        if game_name:
            existing = {
                (str(item.get("from", "")), str(item.get("to", "")))
                for item in getattr(
                    self.legacy,
                    "user_confirmed_mappings_for_game",
                    self.legacy.learned_mappings_for_game,
                )(game_name)
                if isinstance(item, dict)
            }
            pending = [
                item for item in pending
                if (str(item.get("original_term", "")), str(item.get("corrected_term", ""))) not in existing
            ]
        self.learning_list.clear()
        for entry in pending:
            contexts = [str(item) for item in entry.get("contexts", []) if str(item).strip()]
            projects = [Path(str(item)).stem for item in entry.get("projects", []) if str(item).strip()]
            source_note = f" · {projects[-1]}" if projects else ""
            item = QListWidgetItem(
                f"{entry.get('corrected_term', '')}  ·  曾由「{entry.get('original_term', '')}」修正 "
                f"{int(entry.get('occurrence_count', 0))} 次{source_note}"
            )
            item.setData(Qt.ItemDataRole.UserRole, str(entry.get("id", "")))
            confidence = float(entry.get("confidence", 0.0) or 0.0)
            tooltip = [f"置信度：{confidence:.0%}"]
            if projects:
                tooltip.append("来源：" + "、".join(projects[-3:]))
            tooltip.extend(contexts[-3:])
            item.setToolTip("\n".join(tooltip) or "来源：用户人工修改")
            self.learning_list.addItem(item)
        self.learning_count.setText(f"{len(pending)} 条待学习")
        self.learning_panel.setVisible(bool(pending))
        self.learned_title.setVisible(not pending)
        if pending:
            self.learning_list.selectAll()

    def _selected_learning_ids(self):
        selected = self.learning_list.selectedItems()
        return [str(item.data(Qt.ItemDataRole.UserRole) or "") for item in selected]

    def _learning_destination(self, mode):
        if mode == "project":
            project = getattr(getattr(self.owner, "studio_page", None), "project", None)
            if project and project.glossary_ids:
                return str(project.glossary_ids[0])
        if mode == "profile":
            profile = getattr(self.owner, "current_project_profile", None)
            glossaries = getattr(profile, "glossary_ids", None)
            if glossaries:
                return str(glossaries[0])
        return str(self.state.get("game", "") or self.game_box_text()).strip()

    def _accept_learning_suggestions(self, mode):
        candidate_ids = self._selected_learning_ids()
        destination = self._learning_destination(mode)
        if not candidate_ids:
            self._show_toast("请选择要接受的自动学习建议。")
            return
        if not destination:
            self._show_toast("请先选择词库，再接受建议。")
            return
        accepted = self._learning_store.accept(
            candidate_ids,
            destination,
            add_mapping=self.legacy.add_learned_mapping,
        )
        self._mappings_cache.pop(destination, None)
        self.refresh_learning_suggestions()
        if self._game_identity(destination) == self._game_identity(self.state.get("game", "")):
            self.refresh_current_game()
        self._show_toast(f"已将 {accepted} 条建议加入《{destination}》词库。")

    def _ignore_learning_suggestions(self):
        candidate_ids = self._selected_learning_ids()
        if not candidate_ids:
            self._show_toast("请选择要忽略的自动学习建议。")
            return
        ignored = self._learning_store.ignore(candidate_ids)
        self.refresh_learning_suggestions()
        self._show_toast(f"已忽略 {ignored} 条建议。")

    def refresh_builtin(self, *_args):
        query = self.builtin_search.text().strip().casefold()
        game_name = self.state.get("game", "")
        entries = self._reference_entries_for_game(game_name) if game_name else []
        categories = sorted({entry["category"] for entry in entries if entry.get("category")})
        current_category = str(self.builtin_category.currentData() or "")
        existing_categories = [
            str(self.builtin_category.itemData(index) or "")
            for index in range(self.builtin_category.count())
        ]
        desired_categories = ["", *categories]
        if existing_categories != desired_categories:
            self.builtin_category.blockSignals(True)
            self.builtin_category.clear()
            self.builtin_category.addItem("全部分类", "")
            for category in categories:
                self.builtin_category.addItem(category, category)
            category_index = self.builtin_category.findData(current_category)
            self.builtin_category.setCurrentIndex(max(0, category_index))
            self.builtin_category.blockSignals(False)
        category_filter = str(self.builtin_category.currentData() or "")
        self.builtin.clear()
        for entry in entries:
            name = entry["name"]
            category = entry["category"]
            if query and query not in f"{name} {category} {entry.get('source', '')}".casefold():
                continue
            if category_filter and category != category_filter:
                continue
            item = QListWidgetItem(f"{name}  ·  {category}")
            item.setData(Qt.ItemDataRole.UserRole, dict(entry))
            item.setToolTip(entry.get("source", ""))
            self.builtin.addItem(item)
        loaded = self.state["loaded"]
        if loaded:
            if current_language() == "en":
                summary = ", ".join(f"{label} {unique}" for label, _count, unique in loaded)
                suffix = (
                    f" · {len(self.state['builtin_names'])} total, {self.builtin.count()} shown"
                    if query else f" · {summary}"
                )
                self.builtin_toggle.setText(f"Built-in references{suffix}")
            else:
                loaded_labels = {"skill": "技能", "spirit": "精灵", "profile": "资料"}
                summary = "、".join(
                    f"{loaded_labels.get(str(label), label)} {unique} 个"
                    for label, _count, unique in loaded
                )
                suffix = (
                    f" · 共 {len(self.state['builtin_names'])} 个，当前显示 {self.builtin.count()} 个"
                    if query else f" · {summary}"
                )
                self.builtin_toggle.setText(f"内置参考{suffix}")
        else:
            self.builtin_toggle.setText(
                "This content has no built-in library" if current_language() == "en"
                else "当前游戏没有内置词库"
            )

    def refresh_current_game(self):
        import time as _t
        _t0 = _t.perf_counter()
        game_name = self.state["game"]
        type_labels = self._type_labels()
        selected_type = (
            getattr(self.legacy, "learned_content_type", lambda _name: "game")(game_name)
            if game_name
            else ""
        )
        self.selected_title.setText(
            f"{game_name}  ·  {type_labels.get(selected_type, translate('其它内容', current_language()))}"
            if game_name
            else translate("请选择游戏 / 内容", current_language())
        )
        # P0-5: MUST profile real timings for "点击 原神 → 650 条首次显示".
        # Segments (as requested): click handler, disk read, JSON parse (if any inside legacy), library lookup,
        # model reset (state), row creation (model list), style/polish (delegate paint), first paint.
        t_click = getattr(self, "_term_click_ts", None)
        if GUI_PROFILE_ENABLED and t_click:
            print(f"[perf] Term click→handler ~{int((_t.perf_counter()-t_click)*1000)}ms game={game_name!r}")
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term switch start game={game_name!r} cached={'yes' if game_name in self._mappings_cache else 'no'}")
        t0 = _t.perf_counter()
        if game_name:
            if game_name in self._mappings_cache:
                t_lookup0 = _t.perf_counter()
                self.state["mappings"] = self._mappings_cache[game_name]
                t_lookup1 = _t.perf_counter()
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term mappings cache hit {game_name!r} lookup~{int((t_lookup1-t_lookup0)*1000)}ms")
            else:
                t_disk0 = _t.perf_counter()
                raw = getattr(
                    self.legacy,
                    "user_confirmed_mappings_for_game",
                    self.legacy.learned_mappings_for_game,
                )(game_name)
                t_disk1 = _t.perf_counter()
                self.state["mappings"] = raw or []
                self._mappings_cache[game_name] = self.state["mappings"]
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term disk+parse {game_name!r} ~{int((t_disk1-t_disk0)*1000)}ms rows={len(self.state['mappings'])}")
                # "JSON parse" is inside legacy call for this baseline; we log disk+parse combined as requested.
            # model "reset" = state assignment above; now row creation (model) + paint below
            if game_name in self._builtin_cache:
                self.state["builtin_names"], self.state["loaded"] = self._builtin_cache[game_name]
            else:
                t_b0 = _t.perf_counter()
                self.state["builtin_names"], self.state["loaded"] = self.builtin_for_game(game_name)
                t_b1 = _t.perf_counter()
                self._builtin_cache[game_name] = (self.state["builtin_names"], self.state["loaded"])
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term builtin load {game_name!r} ~{int((t_b1-t_b0)*1000)}ms")
        else:
            self.state["builtin_names"], self.state["loaded"] = [], []
        t_state = _t.perf_counter()
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term state+lookup ~{int((t_state-t0)*1000)}ms")
        # Now the visible "row creation" step: populate model (no QWidget per row)
        t_row0 = _t.perf_counter()
        self.refresh_learned()
        self.refresh_learning_suggestions()
        self.refresh_builtin()
        t_row1 = _t.perf_counter()
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term row creation (model set) ~{int((t_row1-t_row0)*1000)}ms")
        self.selected_stats.setText(
            (
                f"{len(self.state['mappings'])} confirmed"
                if current_language() == "en"
                else f"{len(self.state['mappings'])} 条已确认"
            ) if game_name else translate("尚未选择", current_language())
        )
        self.official_stats.setText(
            (
                f"{len(self.state['builtin_names'])} references"
                if current_language() == "en"
                else f"{len(self.state['builtin_names'])} 条参考"
            )
            if game_name
            else translate("0 条参考", current_language())
        )
        # Schedule the viewport paint without entering a nested event loop from
        # a selection handler.
        try:
            vp = self.listing.viewport()
            if vp is not None:
                vp.update()
        except Exception:
            pass
        t_paint = _t.perf_counter()
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term viewport update scheduled ~{int((t_paint-t_row1)*1000)}ms")
        total = (t_paint - (t_click or t0)) * 1000 if (t_click or t0) else (t_paint - t0) * 1000
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term TOTAL click→update scheduled ~{int(total)}ms game={game_name!r} rows={len(self.state.get('mappings',[]))}")
        _dt = (_t.perf_counter() - _t0) * 1000
        try:
            # P0-5: always emit real measured timing for 650-row switch (disk vs cache)
            if GUI_PROFILE_ENABLED:
                print(f"[perf] Term refresh_current_game {game_name or ''} ~{int(_dt)}ms (mappings={len(self.state.get('mappings',[]))}, builtin={len(self.state.get('builtin_names',[]))})")
            if GUI_PROFILE_ENABLED and hasattr(self, "_term_click_ts") and self._term_click_ts:
                _total = (_t.perf_counter() - self._term_click_ts) * 1000
                print(f"[perf] Term click→first table ~{int(_total)}ms game={game_name!r}")
                self._term_click_ts = None
        except Exception:
            pass
        enabled = bool(game_name)
        for widget in (
            self.search,
            self.listing,
            self.builtin,
            self.builtin_search,
            self.builtin_category,
            self.builtin_select_category,
            self.builtin_add_selected,
            self.term_editor,
            self.term_category,
            self.add_term_button,
            self.smart_build_button,
            self.import_terms,
        ):
            widget.setEnabled(enabled)
        is_current = enabled and self._current_game_in_batch()
        self.use_game.setEnabled(enabled and not is_current)
        self.use_game.setText(
            ("✓ Used in this batch" if is_current else "Use in this batch")
            if current_language() == "en"
            else ("✓ 已用于本批字幕" if is_current else "用于本批字幕")
        )
        # 删除游戏只对非保护游戏可用（C7 与删除术语分离）
        protected = self._game_identity(game_name) in self.protected_game_ids
        self.delete_game_button.setEnabled(enabled and not protected)
        self.delete_game_button.setIcon(
            qta.icon("fa5s.trash-alt", color="#8a5a4c", color_disabled="#8a5a4c")
        )
        self.delete_game_button.setToolTip(
            translate(
                "内置/受保护游戏不可删除"
                if protected else "删除当前游戏及其术语",
                current_language(),
            )
        )
        self.library_badge.setText(
            f"{self.game_list.count()} games" if current_language() == "en"
            else f"{self.game_list.count()} 个游戏"
        )
        # 游戏搜索仅在列表较多时出现（C5 搜索降级）
        self.game_search.setVisible(self.game_list.count() > 8)
        self._refresh_game_item_counts()
        self._refresh_batch_bar()
        self.update_remove_action()

    def update_remove_action(self):
        selected = len(self.listing.selectionModel().selectedRows(0))
        self.remove_terms.setText(
            (f"Delete selected terms ({selected})" if selected else "Delete selected terms")
            if current_language() == "en"
            else (f"删除所选术语（{selected}）" if selected else "删除所选术语")
        )
        self.remove_terms.setEnabled(bool(selected))

    # ------------------------------------------------------------ 交互

    def select_game(self, current, _previous=None):
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            row = self.game_list.itemWidget(item)
            if isinstance(row, TermGameListRow):
                row.set_selected(item is current)
        game_name = str(current.data(Qt.ItemDataRole.UserRole)) if current else ""
        self.state["game"] = game_name
        self.search.clear()
        # P0 perf: switch header instantly (<100ms feel), defer the 650-row table build.
        type_labels = self._type_labels()
        selected_type = (
            getattr(self.legacy, "learned_content_type", lambda _name: "game")(game_name)
            if game_name else ""
        )
        self.selected_title.setText(
            f"{game_name}  ·  {type_labels.get(selected_type, translate('其它内容', current_language()))}"
            if game_name else translate("请选择游戏 / 内容", current_language())
        )
        # Use cached counts if available for instant badge
        mcount = len(self._mappings_cache.get(game_name, [])) if game_name else 0
        bcount = len(self._builtin_cache.get(game_name, ([],[]))[0]) if game_name else 0
        if game_name:
            self.selected_stats.setText(
                (
                    f"{mcount} confirmed"
                    if current_language() == "en"
                    else f"{mcount} 条已确认"
                )
                if mcount or bcount
                else translate("加载中…", current_language())
            )
        else:
            self.selected_stats.setText(translate("尚未选择", current_language()))
        # Defer the real table + builtin list population to next tick for instant switch feel.
        # P0-5: record click->handler time here (select_game is the click handler for sidebar).
        import time as _t
        self._term_click_ts = _t.perf_counter()
        try:
            if GUI_PROFILE_ENABLED:
                print(f"[perf] Term select_game handler enter game={game_name!r}")
        except Exception:
            pass
        QTimer.singleShot(0, self.refresh_current_game)

    def apply_filter(self, _text=""):
        self.refresh_learned()
        self.refresh_builtin()
        if self.state["game"]:
            self.selected_stats.setText(
                f"{len(self.state['mappings'])} confirmed"
                if current_language() == "en"
                else f"{len(self.state['mappings'])} 条已确认"
            )

    def _toggle_search(self):
        self._search_visible = not self._search_visible
        self.search.setVisible(self._search_visible)
        if self._search_visible:
            self.search.setFocus()
        else:
            self.search.clear()
            self.refresh_learned()

    def _toggle_builtin(self):
        self._builtin_expanded = not self._builtin_expanded
        self.builtin_panel.setVisible(self._builtin_expanded)
        self.builtin.setVisible(self._builtin_expanded)
        if self._builtin_expanded:
            self.listing.hide()
            self.listing_empty.hide()
        else:
            self.refresh_learned()
        self.builtin_toggle.setIcon(
            _icon("fa5s.chevron-down" if self._builtin_expanded else "fa5s.chevron-right")
        )

    def _select_visible_references(self):
        for index in range(self.builtin.count()):
            item = self.builtin.item(index)
            if item is not None and not item.isHidden():
                item.setSelected(True)

    def _add_selected_references(self):
        game_name = self.state.get("game", "")
        if not game_name:
            return
        added = 0
        for item in self.builtin.selectedItems():
            entry = item.data(Qt.ItemDataRole.UserRole)
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            if name and self.legacy.add_learned_mapping(
                game_name,
                name,
                name,
                category=str(entry.get("category") or "其他"),
                origin="用户确认",
            ):
                added += 1
        if added:
            self._mappings_cache.pop(game_name, None)
            self.refresh_current_game()
            self._refresh_game_item_counts()
            self._show_toast(f"已将 {added} 条参考加入已确认术语。")
        else:
            self._show_toast("所选参考已在已确认术语中。")

    def create_game(self):
        game_name = self._canonical(self.game_input.text())
        if not game_name:
            self.game_input.setFocus()
            return
        getattr(self.legacy, "ensure_learned_content", lambda *_args: True)(
            game_name, str(self.content_type.currentData() or "game")
        )
        self.add_game_item(game_name, select=True)
        self.game_input.clear()
        self.library_badge.setText(
            f"{self.game_list.count()} games"
            if current_language() == "en"
            else f"{self.game_list.count()} 个游戏"
        )
        self.owner.term_hint.setText(
            f"Created the {game_name} term library"
            if current_language() == "en"
            else f"已创建《{game_name}》术语库"
        )

    def delete_current_game(self):
        game_name = self.state["game"]
        if not game_name or self._game_identity(game_name) in self.protected_game_ids:
            return
        self._show_delete_game_confirm(game_name)

    def _show_delete_game_confirm(self, game_name: str):
        """Warm in-app confirm for deleting a game term set (no native black dialog)."""
        if hasattr(self, "_del_game_sheet") and self._del_game_sheet is not None:
            try:
                self._del_game_sheet.setParent(None)
            except Exception:
                pass
        dim = QFrame(self)
        dim.setObjectName("termDelDim")
        dim.setStyleSheet(f"background: {_sheet_theme().overlay_scrim}; border:0;")
        dim.setGeometry(self.rect())
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termDelSheet")
        sheet.setStyleSheet(
            f"QFrame#termDelSheet {{ background:{_sheet_theme().surface}; border:1px solid {_sheet_theme().border}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        q = QLabel(f"要从术语库中删除《{game_name}》以及它的术语吗？\n内置词库文件不会被修改。")
        q.setWordWrap(True)
        q.setStyleSheet("font-weight:600;")
        lay.addWidget(q)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        do_del = QPushButton("删除")
        do_del.setStyleSheet(
            "QPushButton { background:#f6e9e5; color:#8a5a4c; border:1px solid #e3c9c2; border-radius:10px; padding:6px 14px; font-weight:700; }"
            "QPushButton:hover { background:#f3e0db; }"
        )
        row.addWidget(cancel)
        row.addWidget(do_del)
        lay.addLayout(row)

        def _place():
            pr = self.rect()
            sw, sh = 420, 140
            sheet.setGeometry((pr.width() - sw)//2, max(40, (pr.height() - sh)//2 - 10), sw, sh)

        _place()
        sheet.show()
        sheet.raise_()

        def _cleanup():
            try:
                dim.deleteLater()
            except Exception:
                pass
            try:
                sheet.deleteLater()
            except Exception:
                pass
            self._del_game_sheet = None
            self._del_game_dim = None

        self._del_game_sheet = sheet
        self._del_game_dim = dim

        def _confirm():
            identity = self._game_identity(game_name)
            learned_deleted = getattr(
                self.legacy, "delete_learned_game", lambda _name: False
            )(game_name)
            getattr(self.legacy, "delete_runtime_game_history", lambda _name: False)(game_name)
            profile_hidden = False
            if identity in self.profile_game_ids:
                profile_hidden = getattr(
                    self.legacy, "hide_runtime_game_profile", lambda _name: False
                )(game_name)
            enabled_ids = [
                item for item in self.owner._enabled_glossary_ids()
                if item != identity
            ]
            self.owner.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
            self.owner.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled_ids
            self.owner._save_glossary_settings()
            if self._game_identity(self.game_box_text()) == self._game_identity(game_name):
                self.owner.game_box.setCurrentText("")
                self.owner.terms.setChecked(False)
            # remove from list if present
            for i in range(self.game_list.count()):
                it = self.game_list.item(i)
                if it and self._game_identity(it.data(Qt.ItemDataRole.UserRole) or it.text()) == self._game_identity(game_name):
                    self.game_list.takeItem(i)
                    break
            self.state["game"] = ""
            _cleanup()
            if self.game_list.count():
                self.game_list.setCurrentRow(0)
            else:
                self.refresh_current_game()
            self.owner.term_hint.setText(
                f"Deleted {game_name} and its terms"
                if current_language() == "en"
                else (
                    f"已删除《{game_name}》及其术语"
                    if learned_deleted or profile_hidden
                    else f"《{game_name}》没有可删除的用户术语"
                )
            )

        def _cancel():
            _cleanup()

        do_del.clicked.connect(_confirm)
        cancel.clicked.connect(_cancel)
        sheet.installEventFilter(self)
        self._del_game_cleanup = _cleanup

    def add_single_term(self):
        # 2026-09-02：未选择游戏/内容时不再静默返回（表现为"没办法添加词语"）——
        # 落到「通用词库」并提示；输入为空也给 toast 反馈。
        game_name = str(self.state.get("game") or "").strip()
        if not game_name:
            game_name = "通用词库"
            self._show_toast("未选择游戏/内容，已添加到「通用词库」")
        value = self.term_editor.text().strip()
        if not value:
            self._show_toast("请先输入术语内容（原文或 原文=译名）")
            return
        source, target = self.parse_term(value)
        category = str(self.term_category.currentData() or "其他")
        if self.legacy.add_learned_mapping(
            game_name,
            source,
            target,
            category=category,
            origin="手动",
        ):
            self.term_editor.clear()
            if not self.state.get("game"):
                self.state["game"] = game_name
                self.add_game_item(game_name, select=True)
            self.refresh_current_game()
            self.owner.term_hint.setText(
                f"Added term: {target} ({game_name})"
                if current_language() == "en"
                else f"已添加术语：{target}（《{game_name}》）"
            )
        else:
            # Replace native info with a small warm in-app toast sheet.
            self._show_toast(f"添加术语失败：该术语已存在或内容为空。")

    def _show_toast(self, text: str, ms: int = 1600):
        """Tiny warm toast over current view (no native dialog)."""
        try:
            t = QLabel(text, self)
            t.setObjectName("termToast")
            toast_theme = _sheet_theme()
            t.setStyleSheet(f"background:{toast_theme.surface_elevated}; color:{toast_theme.text}; border:1px solid {toast_theme.border}; border-radius:10px; padding:8px 12px;")
            t.setWordWrap(True)
            t.adjustSize()
            pr = self.rect()
            tw, th = t.sizeHint().width(), t.sizeHint().height()
            t.setGeometry((pr.width() - tw)//2, pr.height() - th - 16, tw, th)
            t.show()
            t.raise_()
            QTimer.singleShot(ms, lambda: (t.hide(), t.deleteLater()))
        except Exception:
            pass

    # ------------------------- P0: Warm in-app Edit / Delete (no native black dialogs) -------------------------

    def _show_edit_sheet(self, mapping: dict):
        """Show a warm styled edit sheet inside the term library card (hosted or standalone).
        Replaces QInputDialog to avoid black system dialogs.
        """
        game_name = self.state["game"]
        if not game_name:
            return
        source = str(mapping.get("from") or "")
        target = str(mapping.get("to") or "")
        current = target if source == target else f"{source} → {target}"

        # Local dim layer + card (child of this content so no new HWND).
        if hasattr(self, "_edit_sheet") and self._edit_sheet is not None:
            try:
                self._edit_sheet.setParent(None)
            except Exception:
                pass

        dim = QFrame(self)
        dim.setObjectName("termEditDim")
        dim.setStyleSheet(f"background: {_sheet_theme().overlay_scrim}; border:0;")
        dim.setGeometry(self.rect())
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termEditSheet")
        sheet.setStyleSheet(
            f"QFrame#termEditSheet {{ background:{_sheet_theme().surface}; border:1px solid {_sheet_theme().border}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        title = QLabel("编辑术语")
        title.setStyleSheet("font-weight:700; font-size:14px; color:#292a27;")
        lay.addWidget(title)

        form = QFormLayout()
        form.setContentsMargins(0, 4, 0, 4)
        form.setSpacing(6)

        term_edit = QLineEdit(current)
        term_edit.setPlaceholderText("专名，或 错词 → 正确词")
        form.addRow("术语 / 错词 → 正确词", term_edit)

        cat = QComboBox()
        for c in ("角色", "Boss", "物品", "方块", "阵营", "地点", "人物", "模型", "技能", "事件", "其他"):
            cat.addItem(c, c)
        cur_cat = self._mapping_category(mapping) or "其他"
        idx = cat.findData(cur_cat)
        if idx >= 0:
            cat.setCurrentIndex(idx)
        form.addRow("分类", cat)
        lay.addLayout(form)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        save = QPushButton("保存")
        save.setObjectName("workshopAction")
        row.addWidget(cancel)
        row.addWidget(save)
        lay.addLayout(row)

        def _place():
            # center sheet over current view
            pr = self.rect()
            sw, sh = 420, 180
            sheet.setGeometry((pr.width() - sw)//2, max(40, (pr.height() - sh)//2 - 20), sw, sh)

        _place()
        sheet.show()
        sheet.raise_()
        term_edit.setFocus()
        term_edit.selectAll()

        def _cleanup():
            try:
                dim.deleteLater()
            except Exception:
                pass
            try:
                sheet.deleteLater()
            except Exception:
                pass
            self._edit_sheet = None
            self._edit_dim = None

        self._edit_sheet = sheet
        self._edit_dim = dim

        def _save():
            val = term_edit.text().strip()
            if not val:
                _cleanup()
                return
            new_source, new_target = self.parse_term(val)
            if (new_source, new_target) == (source, target) and (cat.currentData() or "其他") == self._mapping_category(mapping):
                _cleanup()
                return
            ok = self.legacy.add_learned_mapping(
                game_name, new_source, new_target,
                category=str(cat.currentData() or "其他"),
                origin=self._mapping_origin(mapping),
            )
            if not ok:
                # keep simple; surface via owner hint
                self.owner.term_hint.setText("修改后的术语已存在或内容为空")
                _cleanup()
                return
            self.legacy.delete_learned_mappings(game_name, [(source, target)])
            _cleanup()
            self.refresh_current_game()

        def _cancel():
            _cleanup()

        save.clicked.connect(_save)
        cancel.clicked.connect(_cancel)
        # allow Esc on sheet
        sheet.installEventFilter(self)

        # keep refs so we can close on resize etc.
        self._edit_cleanup = _cleanup

    def _show_delete_confirm(self, key):
        """Small warm delete confirm, replacing QMessageBox.question."""
        game_name = self.state["game"]
        if not game_name:
            return
        source, target = key
        label = target if source == target else f"{source} → {target}"

        if hasattr(self, "_del_sheet") and self._del_sheet is not None:
            try:
                self._del_sheet.setParent(None)
            except Exception:
                pass

        dim = QFrame(self)
        dim.setObjectName("termDelDim")
        dim.setStyleSheet(f"background: {_sheet_theme().overlay_scrim}; border:0;")
        dim.setGeometry(self.rect())
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termDelSheet")
        sheet.setStyleSheet(
            f"QFrame#termDelSheet {{ background:{_sheet_theme().surface}; border:1px solid {_sheet_theme().border}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        q = QLabel(f"确定删除「{label}」吗？")
        q.setWordWrap(True)
        q.setStyleSheet("font-weight:600;")
        lay.addWidget(q)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        do_del = QPushButton("删除")
        # low-saturation danger
        do_del.setStyleSheet(
            "QPushButton { background:#f6e9e5; color:#8a5a4c; border:1px solid #e3c9c2; border-radius:10px; padding:6px 14px; font-weight:700; }"
            "QPushButton:hover { background:#f3e0db; }"
        )
        row.addWidget(cancel)
        row.addWidget(do_del)
        lay.addLayout(row)

        def _place():
            pr = self.rect()
            sw, sh = 360, 120
            sheet.setGeometry((pr.width() - sw)//2, max(40, (pr.height() - sh)//2 - 10), sw, sh)

        _place()
        sheet.show()
        sheet.raise_()

        def _cleanup():
            try:
                dim.deleteLater()
            except Exception:
                pass
            try:
                sheet.deleteLater()
            except Exception:
                pass
            self._del_sheet = None
            self._del_dim = None

        self._del_sheet = sheet
        self._del_dim = dim

        def _confirm():
            self.legacy.delete_learned_mappings(game_name, [key])
            _cleanup()
            self.refresh_current_game()

        def _cancel():
            _cleanup()

        do_del.clicked.connect(_confirm)
        cancel.clicked.connect(_cancel)
        sheet.installEventFilter(self)
        self._del_cleanup = _cleanup

    def edit_mapping(self, mapping: dict):
        self._show_edit_sheet(mapping)

    def delete_mapping(self, key):
        self._show_delete_confirm(key)

    def remove_selected_terms(self):
        """P0-5: use model data, not QTableWidget .item()."""
        game_name = self.state["game"]
        if not game_name:
            return
        keys = []
        for idx in self.listing.selectionModel().selectedRows(0):
            rd = self._term_model.data_for_row(idx.row()) if hasattr(self, "_term_model") else None
            if rd:
                st = (rd.get("source"), rd.get("target"))
                if st[0] and st[1]:
                    keys.append(st)
        if keys and self.legacy.delete_learned_mappings(game_name, keys):
            self.refresh_current_game()

    # P0-5: action handlers for the table (no per-row QWidgets)
    def _on_table_double_click(self, idx: QModelIndex):
        if not idx.isValid():
            return
        rd = self._term_model.data_for_row(idx.row()) if hasattr(self, "_term_model") else None
        if rd and rd.get("raw"):
            self.edit_mapping(rd["raw"])

    def _on_table_clicked(self, idx: QModelIndex):
        if not idx.isValid():
            return
        # Only react on the 操作 column (col 3) for quick edit
        if idx.column() == 3:
            rd = self._term_model.data_for_row(idx.row()) if hasattr(self, "_term_model") else None
            if rd and rd.get("raw"):
                self.edit_mapping(rd["raw"])

    def show_import_dialog(self):
        """P0: Warm hosted import sheet inside TermLibrary content (no native SpringDialog)."""
        game_name = self.state["game"]
        if not game_name:
            return

        # Avoid stacking multiple import sheets
        if hasattr(self, "_import_sheet") and self._import_sheet is not None:
            try:
                self._import_sheet.setParent(None)
            except Exception:
                pass

        dim = QFrame(self)
        dim.setObjectName("termImportDim")
        dim.setStyleSheet(f"background: {_sheet_theme().overlay_scrim}; border:0;")
        dim.setGeometry(self.rect())
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termImportSheet")
        sheet.setStyleSheet(
            f"QFrame#termImportSheet {{ background:{IVORY}; border:1px solid {LINE}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        title = QLabel(f"批量导入术语｜{game_name}")
        title.setStyleSheet("font-weight:700; font-size:14px; color:#292a27;")
        lay.addWidget(title)

        hint = QLabel("每行一条。只写“角色名”表示确认正确写法；也可写“常见错词 → 正确词”。")
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        lay.addWidget(hint)

        editor = QPlainTextEdit()
        editor.setPlaceholderText("芙宁娜\n水神 → 芙宁娜\n星见雅")
        lay.addWidget(editor, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        do_imp = QPushButton("导入")
        do_imp.setObjectName("workshopAction")
        row.addWidget(cancel)
        row.addWidget(do_imp)
        lay.addLayout(row)

        def _place():
            pr = self.rect()
            sw = min(560, max(420, pr.width() - 80))
            sh = min(420, max(260, pr.height() - 120))
            sheet.setGeometry((pr.width() - sw)//2, max(24, (pr.height() - sh)//2 - 10), sw, sh)

        _place()
        sheet.show()
        sheet.raise_()
        editor.setFocus()

        def _cleanup():
            try:
                dim.deleteLater()
            except Exception:
                pass
            try:
                sheet.deleteLater()
            except Exception:
                pass
            self._import_sheet = None
            self._import_dim = None

        self._import_sheet = sheet
        self._import_dim = dim

        def _save():
            added = 0
            for raw in editor.toPlainText().splitlines():
                value = str(raw or "").strip()
                if not value or value.startswith("#"):
                    continue
                source, target = self.parse_term(value)
                if self.legacy.add_learned_mapping(
                    game_name, source, target, category="其他", origin="批量导入"
                ):
                    added += 1
            _cleanup()
            self.refresh_current_game()
            self.owner.term_hint.setText(
                f"Imported {added} terms into {game_name}"
                if current_language() == "en"
                else f"已批量导入 {added} 条术语到《{game_name}》"
            )

        def _cancel():
            _cleanup()

        do_imp.clicked.connect(_save)
        cancel.clicked.connect(_cancel)
        sheet.installEventFilter(self)
        self._import_cleanup = _cleanup

    def use_selected_game(self):
        game_name = self.state["game"]
        if not game_name:
            return
        self.owner.game_box.setCurrentText(game_name)
        self.owner.terms.setChecked(True)
        self.legacy.save_runtime_game_history(game_name)
        identity = self._game_identity(game_name)
        enabled = list(self.owner._enabled_glossary_ids())
        if identity and identity not in enabled:
            enabled.append(identity)
        self.owner.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
        self.owner.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled
        self.owner._save_glossary_settings()
        self.owner.term_hint.setText(
            f"This batch will use the {game_name} term library"
            if current_language() == "en"
            else f"本批字幕将使用《{game_name}》术语库"
        )
        self.refresh_current_game()

    def _current_game_in_batch(self) -> bool:
        game_name = self.state["game"]
        if not game_name:
            return False
        identity = self._game_identity(game_name)
        return bool(identity) and identity in self.owner._enabled_glossary_ids()

    def _refresh_batch_bar(self):
        enabled_ids = self.owner._enabled_glossary_ids()
        in_batch = self._current_game_in_batch()
        if in_batch:
            self.batch_status.setText(
                translate("当前词库已用于本批", current_language())
            )
            self.batch_toggle.setText(
                translate("从本批移除", current_language())
            )
        else:
            self.batch_status.setText(
                f"{len(enabled_ids)} term libraries enabled for this batch"
                if current_language() == "en"
                else f"本批已启用 {len(enabled_ids)} 个词库"
            )
            self.batch_toggle.setText(translate("加入本批", current_language()))
        self.batch_toggle.setEnabled(bool(self.state["game"]))

    def toggle_current_game_in_batch(self):
        game_name = self.state["game"]
        if not game_name:
            return
        identity = self._game_identity(game_name)
        if not identity:
            return
        enabled = list(self.owner._enabled_glossary_ids())
        if identity in enabled:
            enabled = [item for item in enabled if item != identity]
            self.owner.term_hint.setText(
                f"Removed {game_name} from this batch"
                if current_language() == "en"
                else f"已从本批移除《{game_name}》"
            )
        else:
            enabled.append(identity)
            self.owner.term_hint.setText(
                f"Added {game_name} to this batch"
                if current_language() == "en"
                else f"已将《{game_name}》加入本批"
            )
        self.owner.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
        self.owner.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled
        self.owner._save_glossary_settings()
        self._refresh_batch_bar()

    def open_smart_build(self):
        game_name = self.state["game"]
        if not game_name:
            return
        # P0: host inside ModalHost (no new native window). Content at final size; backdrop fade only.
        content = SmartGlossaryDialog(self.owner, game_name, self.owner._modal_host.body if hasattr(self.owner, "_modal_host") else self)
        mw = self.owner
        if hasattr(mw, "_modal_host"):
            def _after():
                self.refresh_current_game()
            mw._modal_host.show_content(
                content,
                title=f"智能建词｜{game_name}",
                size=(980, 720),
                min_size=(760, 560),
                on_closed=_after,
            )
        else:
            # Fallback path (tests/capture): wrap
            from twobyteasr.main_ui_dialogs import SpringDialog
            host = SpringDialog(self)
            host.setWindowTitle(f"智能建词｜{game_name}")
            lay = QVBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(content, 1)
            host.resize(980, 720)
            host.show()
            QTimer.singleShot(0, self.refresh_current_game)
