"""Term Library presentation widgets and models."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import Counter
from copy import deepcopy
from .glossary_write_feedback import glossary_write_errors
from pathlib import Path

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
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QMessageBox,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .glossary_learning import GlossaryLearningStore
from .glossary_input import parse_term_line, validate_term_records
from .glossary_nod_flow import NodFlow
from .glossary_page_flow import GlossaryPageFlow
from .glossary_library_row import TermGameListRow
from .glossary_menu import MenuRow
from .glossary_term_cards import TermCardView
from .glossary_words import category_name
from ..i18n import current_language, translate
from ..app.main_ui_helpers import GUI_PROFILE_ENABLED
from ..app.ui_zoom import px
from ..design.main_ui_popup import FramelessPopupCombo
from .glossary_plates import PageDim, Plate
from .library_words import (
    cards_from_sources, count_cards, group_rows, index_spec, library_stats, reference_cards,
    reference_category_label, reference_entries, reference_names,
)
from .main_ui_smart_glossary import SmartGlossaryDialog
from ..design.ui_widgets import AnimatedButton

from ..i18n import bind_text

from ..i18n import tr
from ..design.typography import emphasis_qss


def _sheet_theme():
    """Theme tokens for on-demand sheets/toasts created outside the QSS pipeline."""

    from ..design.theme_manager import theme_definition, theme_key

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
    names = getattr(legacy, "learned_game_names", None)
    if names is not None:
        candidates.extend(canonical(value) for value in names())
    else:
        load = (getattr(legacy, "_learned_term_payload_view", None)
                or getattr(legacy, "load_learned_term_payload", lambda: {}))
        payload = load()
        games = payload.get("games", {}) if isinstance(payload, dict) else {}
        if isinstance(games, dict):
            candidates.extend(canonical(entry.get("game","")) for entry in games.values() if isinstance(entry,dict))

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


def preview_term_import(text, existing=(), *, mapping_mode=False, game=None):
    """Parse existing quick lines/TSV and JSON without writing any user data.

    2026-11-16: a header line may name its columns in any order (术语 / 别名 / 分类 / 忽略 and
    common synonyms, ``term_import_files.header_roles``); ``game`` picks one game of a JSON that
    holds several (they used to be poured together into the current library)."""
    from .ai_term_text import looks_like_ai_answer, map_category, parse_ai_term_text
    from .term_import_files import header_roles, records_from_table
    records = []
    raw = str(text or "").strip(' \r\n')
    if raw.startswith(("{", "[")):
        payload = json.loads(raw)
        if isinstance(payload, dict) and 'concepts' in payload:
            raise ValueError('这是完整多语言词库，请点击“导入多语言…”以保留语言状态与概念关联')
        items = payload if isinstance(payload, list) else payload.get("mappings", payload.get("terms", []))
        if isinstance(payload, dict) and isinstance(payload.get("games"), dict):
            entries = [(str(entry.get("game") or key), entry) for key, entry in payload["games"].items()
                       if isinstance(entry, dict)]
            if game is not None:
                entries = [(name, entry) for name, entry in entries if name == game] or entries[:0]
            items = [row for _name, entry in entries for row in entry.get("mappings", [])]
        for item in items:
            if not isinstance(item, dict):
                continue
            target = str(item.get("to", item.get("canonical", item.get("term", "")))).strip()
            source = str(item.get("from", target)).strip()
            records.append({"from": source, "to": target, "category": str(item.get("category", "其他"))})
            records.extend({"from": str(alias).strip(), "to": target, "category": str(item.get("category", "其他"))} for alias in item.get("aliases", ()) if str(alias).strip())
    elif not mapping_mode and looks_like_ai_answer(raw):
        # 2026-11-30: a web AI's answer (headings, bullets, Markdown tables) keeps its categories.
        records = parse_ai_term_text(raw)
    else:
        roles = None
        for line_number, line in enumerate(raw.splitlines(), 1):
            line = line.strip(' \r')
            if not line or line.startswith(("#", "```")):
                continue
            columns = line.split("\t")
            if "\t" in line:
                found = header_roles(columns)
            else:   # a one-column header only with the words it always took
                found = ['term'] if line.casefold() in {"term", "canonical", "规范词", "标准词", "术语"} else None
            if found is not None and (roles is None or not records):
                roles = found
                continue
            if roles is not None and len(columns) > 1:
                records.extend(records_from_table([(line_number, columns)], roles))
            elif mapping_mode:
                parsed = parse_term_line(line, mapping_mode=mapping_mode)
                parsed['line'] = line_number
                records.append(parsed)
            else:   # 2026-12-10: 规范词, 别名 / 规范词：别名、… / 规范词（别名）/ 甲、乙 / 误识=规范词 too
                from .term_batch import parse_term_paste_line
                for parsed in parse_term_paste_line(line):
                    parsed['line'] = line_number
                    records.append(parsed)
    from .glossary_proofread import CATEGORIES as editor_categories
    from .multilingual_terms_ui import CATEGORIES as multilingual_categories
    kept_categories = set(editor_categories) | set(multilingual_categories)
    for record in records:
        # Table and JSON categories written by an AI (``NPC``, ``区域``) land on the fixed eleven.
        label = str(record.get('category') or '').strip()
        if label and not record.get('category_pending') and label not in kept_categories:
            record['category'] = map_category(label) or label
    from .term_batch import mark_risky
    return mark_risky(validate_term_records(records, existing))


# P0-5: Lightweight model + delegate for 650-row term table.
# No per-row QWidget creation (no setCellWidget for chips or action buttons).
# Category is painted; actions handled via clicked -> edit (bulk delete via toolbar).
class _TermMappingsModel(QAbstractTableModel):
    HEADERS = ["术语 / 纠错", "分类", "来源", "状态", "操作"]
    STATUS_LABELS = {
        "confirmed": "已确认",
        "reference": "参考",
        "hidden": "已隐藏",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []
        self._language = current_language()

    @property
    def materialized_rows(self):
        return getattr(self._rows, "materialized", len(self._rows))

    def positions(self, keys):
        if hasattr(self._rows, "index_of"):
            return {k: pos for k in keys if k is not None and (pos := self._rows.index_of(k)) is not None}
        return {TermCardView._position_key(row): i for i,row in enumerate(self._rows)
                if TermCardView._position_key(row) in keys}

    def set_page(self, page):
        old = self._rows
        same = hasattr(old, "reader") and old.reader.library == page.reader.library and old.filters == page.filters
        delta = page.reader.info["delta"] if same and page.reader.info["previous"] == old.reader.revision else None
        if same and delta and not delta["moved"] and not delta["removed"] and not delta["added"]:
            changes = [(old.index_of(k),page.index_of(k)) for k in delta["changed"]]
            if all(a == b for a,b in changes):
                self._rows = page
                for a,_ in changes:
                    if a is not None:
                        self.dataChanged.emit(self.index(a,0), self.index(a,self.columnCount()-1), [])
                return True
        if same and delta and delta.get("ordered") and not delta["changed"] and bool(delta["added"]) != bool(delta["removed"]):
            adding = bool(delta["added"])
            view = page if adding else old
            positions = sorted(i for key in (delta["added"] or delta["removed"]) if (i := view.index_of(key)) is not None)
            if positions and len(positions) == abs(len(old)-len(page)) and positions[-1]-positions[0]+1 == len(positions):
                if adding:
                    self.beginInsertRows(QModelIndex(),positions[0],positions[-1])
                else:
                    self.beginRemoveRows(QModelIndex(),positions[0],positions[-1])
                self._rows = page
                if adding:
                    self.endInsertRows()
                else:
                    self.endRemoveRows()
                return True
        self.beginResetModel()
        self._rows = page
        self.endResetModel()
        return True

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

    def set_data(self, items: list[dict], *, prepared=False):
        if hasattr(self._rows, "reader"):
            self.beginResetModel()
            self._rows = list(items) if prepared else deepcopy(items)
            self.endResetModel()
            return True
        if items == self._rows:
            return False
        # Background preparation owns these immutable row dictionaries.
        # Ordinary callers keep the existing defensive-copy contract.
        rows = list(items) if prepared else deepcopy(items) if items else []
        old_keys = [row.get('concept_id') or (row.get('target'), row.get('source'), row.get('status')) for row in self._rows]
        new_keys = [row.get('concept_id') or (row.get('target'), row.get('source'), row.get('status')) for row in rows]
        if old_keys == new_keys:
            changed = [i for i, row in enumerate(rows) if row != self._rows[i]]
            self._rows = rows
            self.dataChanged.emit(self.index(changed[0], 0), self.index(changed[-1], self.columnCount() - 1), [])
            return True
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()
        return True

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        return 5

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            if 0 <= section < len(self.HEADERS):
                return translate(self.HEADERS[section], self._language)
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1,
                        Qt.ItemDataRole.UserRole + 2, Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.ForegroundRole):
            return None
        r = self._rows[index.row()]
        col = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if col == 0:
                return r.get("term_text", "")
            if col == 1:
                return translate(r.get("category", "其他"), self._language)
            if col == 2:
                return " / ".join(r.get("origin_labels", ()) or ())
            if col == 3:
                status = str(r.get("status", "reference"))
                if self._language == "en":
                    return {
                        "confirmed": "Confirmed",
                        "reference": "Reference",
                        "hidden": "Hidden",
                    }.get(status, status)
                return self.STATUS_LABELS.get(status, status)
            if col == 4:
                actions = r.get("actions", ())
                return "  ".join(actions)
            return ""
        if role == Qt.ItemDataRole.UserRole:
            return r.get("raw", {})
        if role == Qt.ItemDataRole.UserRole + 1:
            return (r.get("source"), r.get("target"))
        if role == Qt.ItemDataRole.UserRole + 2:
            return str(r.get("status", ""))
        if role == Qt.ItemDataRole.ToolTipRole:
            return r.get("tooltip", "")
        if role == Qt.ItemDataRole.ForegroundRole and col in (1, 2, 4):
            theme = _glossary_theme()
            return QColor(theme.text_secondary if col == 1 else theme.text_muted)
        return None

    def data_for_row(self, row: int):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None


def _glossary_theme():
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    return theme_definition(theme_key())


from ..design.semantic_qss import pill_palette  # noqa: E402


class _CategoryPillDelegate(QStyledItemDelegate):
    """Paint a compact category pill without creating a QWidget per row."""

    def paint(self, painter, option, index):
        painter.save()
        text = str(
            index.data(Qt.ItemDataRole.DisplayRole)
            or translate("其他", current_language())
        )
        theme = _glossary_theme()
        bg, fg, br = (QColor(value) for value in pill_palette(theme)["category"])
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(theme.selected))
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.fillRect(option.rect, QColor(theme.selected))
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


class _StatusPillDelegate(QStyledItemDelegate):
    """Compact status pill: confirmed (green), reference (neutral), hidden (muted)."""

    PALETTE = {
        "confirmed": ("#e2efdd", "#43754b", "#c6dcc2"),
        "reference": ("#f3efe6", "#6d6a5f", "#e3dccc"),
        "hidden": ("#eeeae4", "#9a968b", "#ddd8cf"),
    }

    def paint(self, painter, option, index):
        painter.save()
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        status = str(index.data(Qt.ItemDataRole.UserRole + 2) or "reference")
        theme = _glossary_theme()
        palette = pill_palette(theme)
        bg, fg, br = palette.get(status, palette["reference"])
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor(theme.selected))
        painter.setFont(option.font)
        fm = painter.fontMetrics()
        pill_width = min(option.rect.width() - 10, max(44, fm.horizontalAdvance(text) + 18))
        pill_height = min(22, max(18, option.rect.height() - 8))
        r = QRect(
            option.rect.x() + (option.rect.width() - pill_width) // 2,
            option.rect.y() + (option.rect.height() - pill_height) // 2,
            pill_width,
            pill_height,
        )
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setBrush(QColor(bg))
        painter.setPen(QPen(QColor(br), 1))
        painter.drawRoundedRect(r, pill_height // 2, pill_height // 2)
        painter.setPen(QColor(fg))
        tw = fm.horizontalAdvance(text)
        tx = r.x() + max(0, (r.width() - tw) // 2)
        ty = r.y() + (r.height() + fm.ascent() - fm.descent()) // 2 - 1
        painter.drawText(tx, ty, text)
        painter.restore()

    def sizeHint(self, option, index):
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        return QSize(max(56, option.fontMetrics.horizontalAdvance(text) + 26), 34)


# profile / 图鉴文件里的英文分类 key → 中文展示（用户可见层绝不显示内部字段名）。
class _DrawerFrame(Plate):
    """「名称与译名」, a third card beside the other two (2026-11-13). It takes the height they
    have and scrolls inside; its word-wrapped content must not report a height-for-width that
    would make the page taller than the window."""

    def hasHeightForWidth(self):  # noqa: N802 - Qt API
        return False

    def sizeHint(self):  # noqa: N802 - Qt API
        return QSize(self.minimumWidth(), 0)

    def minimumSizeHint(self):  # noqa: N802 - Qt API
        return QSize(self.minimumWidth(), 0)


class TermLibraryDialog(GlossaryPageFlow, NodFlow, QWidget):
    """术语库与学习记录（C 轮重排）。

    Hosted inside MainWindow ModalHost (no new native top-level window).
    Card chrome (title + X + backdrop + Esc) is provided by the host.
    Dialog card shows at final size immediately; only backdrop fades.
    """

    libraries_changed = Signal()
    _term_rows_prepared = Signal(int, object)
    _batch_summary_ready = Signal(object, object)

    _index_ready = Signal(object, object)

    def __init__(
        self,
        owner: "MainWindow",
        container: QWidget | None = None,
        *,
        page_mode: bool = False,
        deferred: bool = False,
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
            resolve = getattr(self.legacy, "resolve_glossary_identity", lambda _value: "")
            return resolve(value) or self.legacy.runtime_game_identity(canonical(value))

        self._canonical = canonical
        self._game_identity = game_identity
        self.state = {"game": "", "library_id": "", "mappings": [], "builtin_names": [], "loaded": []}
        self._task_manager = None
        self._task_manager_wired = False
        self._search_visible = False
        self._builtin_expanded = False
        # P0 perf: in-memory cache so switching between games (e.g. 原神 <-> 异环) is instant after first load.
        # 650 rows should switch in <200ms when cached. We still pay the first load cost once per game.
        self._mappings_cache: dict[str, list] = {}
        self._library_stats_cache: dict[str, dict[str, int]] = {}
        self._building_game_index = True
        self._sidebar_count_cursor = 0
        self._sidebar_counts_timer = QTimer(self)
        self._sidebar_counts_timer.setSingleShot(True)
        self._sidebar_counts_timer.setInterval(100)
        self._sidebar_counts_timer.timeout.connect(self._fill_next_sidebar_count)
        self._builtin_cache: dict[str, tuple] = {}
        self._builtin_entry_cache: dict[str, list[dict[str, str]]] = {}
        self._term_rows_cache = None
        self._card_index = None
        self._index_requested = None
        self._index_failure = None
        self._index_queued = None
        self._index_building = False
        self._index_ready.connect(self._receive_index)
        self._rows_prepared_async = False
        self._batch_revision = 0
        self._batch_summary_cache = {}
        self._term_conflicts = frozenset()
        self._term_conflict_library = ""
        self._batch_request_key = None
        self._batch_running = False
        self._batch_queued = None
        self._summary_cancel = threading.Event()
        QApplication.instance().aboutToQuit.connect(self._summary_cancel.set)
        self._batch_summary_ready.connect(self._receive_batch_summary)
        self._row_generation = 0
        self._row_build_running = False
        self._row_build_queued = None
        self._row_build_state = None
        self._library_read_stamp = None
        self._library_stamp_observed = False
        self._term_rows_prepared.connect(self._receive_term_rows)
        self._filter_key = None
        self._filter_running = False
        self._filter_pending = False
        self._diagnostics = Counter() if os.environ.get('TWOBYTEASR_GLOSSARY_DIAGNOSTICS') == '1' else None
        self._library_details_timer = QTimer(self)
        self._library_details_timer.setSingleShot(True)
        self._library_details_timer.timeout.connect(self._refresh_library_details)
        self._learning_store = GlossaryLearningStore()
        self._construction = None
        self._construction = self._construction_steps(game_identity)
        if not deferred:
            self.finish_construction()

    @property
    def construction_pending(self) -> bool:
        return self._construction is not None

    def construction_steps(self):
        """Build the rest of the page, yielding between pieces (2026-11-18).

        With ``deferred=True`` the constructor stops before the store reads and
        the widget tree; the term library page drives these steps while it is
        hidden (Home's idle preparation) or one event-loop turn at a time after
        its first frame, instead of one 300-500 ms freeze on the first visit.
        """
        steps = self._construction
        while steps is not None and self._construction is steps:
            try:
                next(steps)
            except StopIteration:
                return
            yield

    def finish_construction(self):
        for _ in self.construction_steps():
            pass

    def _construction_steps(self, game_identity):
        try:
            yield from self._construct(game_identity)
        finally:
            self._construction = None

    def _construct(self, game_identity):
        try:
            getattr(self.legacy, "migrate_user_verified_profile_terms", lambda: 0)()
        except (OSError, ValueError):
            # Damaged, or held by another program: the page still opens, the next one tries again.
            logging.getLogger(__name__).warning('词库文件暂时不能写入，这次没有搬入旧版确认过的词', exc_info=True)
        yield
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
        yield
        yield from self._build_steps(games)
        yield
        from .multilingual_terms_ui import install
        install(self)
        yield
        for index, entry in enumerate(getattr(self.legacy, "glossary_catalog", lambda: [])()):
            self.add_game_item(entry["name"], library_id=entry["id"])
            if index % 8 == 7:
                yield
        self.libraries_changed.connect(self._notify_owner_library_changed)
        self._building_game_index = False
        self._sidebar_counts_timer.start()
        # Do not setCurrentRow(0) here — that triggers sync heavy refresh_current_game.
        # After show(), the owner will kick refresh on next tick. If no games, just enable editor focus later.
        if not self.game_list.count():
            QTimer.singleShot(0, self, self.word_box.text.setFocus)

    # ------------------------------------------------------------ helpers

    def game_box_text(self) -> str:
        return self.owner.game_box.currentText()

    def _library_key(self, name=None):
        name = self.state.get("game", "") if name is None else str(name)
        if name == self.state.get("game") and self.state.get("library_id"):
            return str(self.state["library_id"])
        return getattr(self.legacy, "resolve_glossary_identity", lambda _name: "")(name) or name

    def _notify_owner_library_changed(self):
        from .visual_emphasis import refresh_visual_glossary
        refresh_visual_glossary(getattr(self.owner, '_studio_page_instance', None))
        refresh = getattr(self.owner, "_refresh_content_choices", None)
        if callable(refresh):
            refresh()
        self._refresh_batch_bar()

    def _notify_library_changed(self):
        # An explicit mutation signal, never a periodic full-library reload.
        self._index_requested = None
        self._index_failure = None
        self._card_index = None
        self._mappings_cache.clear()
        self._library_stats_cache.clear()
        self._builtin_cache.clear()
        self._builtin_entry_cache.clear()
        self._term_rows_cache = None
        self._batch_revision += 1
        self._row_generation += 1
        self._row_build_state = None
        self._filter_key = None
        self.libraries_changed.emit()

    def builtin_for_game(self, game_name):
        """(全部参考名, 资料构成, 已隐藏参考名)——统一主列表的数据底座。"""
        return reference_names(self.legacy, game_name, self._library_key(game_name))

    def _references(self, game_name):
        if game_name not in self._builtin_cache:
            self._builtin_cache[game_name] = self.builtin_for_game(game_name)
        return self._reference_entries_for_game(game_name)

    def _reference_entries_for_game(self, game_name):
        """内置参考条目（含隐藏标记与 profile 别名/分类），用于统一主列表。"""
        if str(self._library_key(game_name)).startswith('library:'):
            return []
        if game_name not in self._builtin_entry_cache:
            names, _loaded, hidden = self._builtin_cache.get(game_name, ([], [], []))
            self._builtin_entry_cache[game_name] = reference_entries(self.legacy, game_name, names, hidden)
        return self._builtin_entry_cache[game_name]

    @staticmethod
    def parse_term(value):
        parsed = parse_term_line(value)
        return parsed['from'], parsed['to']

    def has_pending_edits(self):
        return bool(self._boxes() or (getattr(self, '_edit_pending', None) and self._edit_pending())
                    or (getattr(self, '_import_pending', None) and self._import_pending()))

    def prepare_for_task(self):
        """Resolve visible drafts before navigation or freezing a task snapshot."""
        if getattr(self, 'pending_draft_dialog', None) is not None:
            return False
        if not self.has_pending_edits():
            return True
        preview = self._box_summary()
        if getattr(self, '_edit_pending', None) and self._edit_pending():
            preview += ('\n' if preview else '') + self._edit_preview()
        if getattr(self, '_import_pending', None) and self._import_pending():
            preview += ('\n' if preview else '') + self.import_preview.toPlainText()
        message = QMessageBox(self)
        from ..design.studio_theme import apply_secondary_surface_theme
        apply_secondary_surface_theme(message)
        message.setWindowTitle('词库里还有没记住的词')
        message.setText('这些词写在框里，还没记进词库。识别只会用已经记住的词。')
        message.setInformativeText(preview)
        save = message.addButton('保存并继续', QMessageBox.ButtonRole.AcceptRole)
        discard = message.addButton('放弃输入并继续', QMessageBox.ButtonRole.DestructiveRole)
        message.addButton('返回编辑', QMessageBox.ButtonRole.RejectRole)
        message.setDefaultButton(save)
        self.pending_draft_dialog = message
        try:
            message.exec()
            clicked = message.clickedButton()
        finally:
            self.pending_draft_dialog = None
        if clicked is discard:
            self._drop_boxes()
            if getattr(self, '_edit_cleanup', None):
                self._edit_cleanup()
            if getattr(self, '_import_cleanup', None):
                self._import_cleanup()
            return True
        if clicked is not save:
            return False
        if getattr(self, '_edit_pending', None) and self._edit_pending():
            if not self._edit_submit():
                return False
        if getattr(self, '_import_pending', None) and self._import_pending():
            if not self._import_submit():
                return False
        return self._save_boxes()

    def try_sentence(self):
        from .terminology import GlossarySnapshot, snapshot_glossaries
        from .glossary_diagnostics import diagnose_sentence, diagnostic_text
        from ..recognition.content_scene import resolve_content_scene
        from types import SimpleNamespace
        text = self.term_try_input.text()
        library_id = self._library_key()
        browsed = snapshot_glossaries(self.legacy, (library_id,))
        terms_widget = getattr(self.owner, 'terms', None)
        terms_active = terms_widget is None or terms_widget.isChecked()
        enabled = snapshot_glossaries(self.legacy, self.owner._enabled_glossary_ids() if terms_active else ())
        context = SimpleNamespace(game_name=self.game_box_text(), enable_domain_terms=terms_active,
            enabled_glossary_ids=self.owner._enabled_glossary_ids())
        scene = resolve_content_scene(context, enabled)
        task_snapshot = None
        options = getattr(getattr(self.owner, 'worker', None), 'options', None)
        raw_snapshot = getattr(options, 'glossary_snapshot_json', '')
        if raw_snapshot:
            try:
                task_snapshot = GlossarySnapshot.from_dict(json.loads(raw_snapshot))
            except (TypeError, ValueError, KeyError):
                pass
        self.last_sentence_diagnostic = diagnose_sentence(text, browsed, enabled,
            expected_canonical=self.term_try_expected.text(), scene=scene,
            task_snapshot=task_snapshot, pending=self.has_pending_edits())
        self.term_try_panel.show()
        self.term_try_result.setText(diagnostic_text(self.last_sentence_diagnostic))
        if text.strip():
            from ..app.newbie_tasks import mark
            mark('try_line')
        self.term_try_result.setToolTip('本地词库诊断不调用 AI；后续 AI 建议和拒绝请查看任务详情。')
        # Wrapped labels otherwise have a near-zero minimum in a crowded
        # page and can be compressed into the input row by the outer layout.
        result_height = max(
            self.term_try_result.fontMetrics().lineSpacing() * 2 + 4,
            self.term_try_result.heightForWidth(max(120, self.term_try_result.width())),
        )
        self.term_try_result.setMinimumHeight(result_height)
        self.term_try_panel.layout().invalidate()
        self.term_try_panel.layout().activate()
        self._refresh_try_layout()

    def _refresh_try_layout(self):
        # Propagate a wrapped result's changed minimum before the sibling AI
        # card is positioned. Otherwise a compact button row can leave the
        # old header geometry valid for one layout pass and overlap the trial.
        widget = self.term_try_panel
        while widget is not None and widget is not self:
            layout = widget.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()
            widget.updateGeometry()
            widget = widget.parentWidget()

    def _toggle_try_panel(self):
        visible = self.term_try_panel.isHidden()
        if visible:
            self.show_page('mine')
        self.term_try_panel.setVisible(visible)
        self._refresh_try_layout()
        if visible:
            self.term_try_input.setFocus()

    def _type_labels(self):
        labels = {
            "game": "游戏", "event": "活动", "series": "系列",
            "creator": "创作者", "other": "其它内容",
        }
        return {key: translate(value, current_language()) for key, value in labels.items()}

    # ------------------------------------------------------------ build

    def _build_steps(self, games):
        from .glossary_page_build import build_steps
        yield from build_steps(self, games)

    # ------------------------------------------------------------ pages, hub, sharing

    def _apply_cached_hub_counts(self):
        try:
            from .glossary_hub_ui import cached_counts
            counts = cached_counts(self.legacy)
        except Exception:  # noqa: BLE001 - the tab count is informative only
            counts = None
        if counts is not None:
            self._set_hub_counts(*counts)

    def showEvent(self, event):  # noqa: N802 - Qt API
        super().showEvent(event)
        if self._sidebar_count_cursor < self.game_list.count(): self._sidebar_counts_timer.start()
        if getattr(self, "_hub_counts_checked", False):
            return
        self._hub_counts_checked = True
        from . import glossary_hub as hub
        if hub.catalog_is_fresh(hub.cached_catalog(self.legacy)) or not hub.TRUSTED_HUB_KEYS:
            return
        from .glossary_hub_ui import _run_async

        def counted(catalog, error):
            if error is None and (self.hub_panel is None or not self.hub_panel.loaded_once):
                self._apply_cached_hub_counts()
            if error is None:
                self._refresh_share_nudge()
        _run_async(self, lambda: hub.fetch_catalog(legacy=self.legacy), counted)

    def _refresh_share_nudge(self):
        from . import glossary_hub as hub
        game = self.state.get("game", "")
        key = self._library_key() if game else ""
        confirmed = self._mapping_count()
        show = False
        if game and key and confirmed >= hub.SHARE_PROMPT_MIN_ROWS and not hub.share_prompt_done(key, legacy=self.legacy):
            # Only once the online catalog is known: a game that already has a
            # community library is not worth a prompt (an update goes by 投稿 anyway).
            catalog = hub.cached_catalog(self.legacy)
            if catalog is not None:
                entry = (self.legacy._learned_term_payload_view().get("games") or {}).get(key)
                on_hub = any(self._game_identity(item.get("game", "")) == self._game_identity(game)
                             for item in catalog.entries)
                show = isinstance(entry, dict) and not entry.get("hub") and not on_hub
        if show:
            bind_text(self.share_nudge_text, '这本有 {count} 个词了。分享出去，别的玩家就不用再整理一次。', count=confirmed)
        self._share_wanted = show
        self._refresh_nod_strip()

    def _dismiss_share_nudge(self):
        from . import glossary_hub as hub
        key = self._library_key()
        if key:
            hub.mark_share_prompt_done(key, legacy=self.legacy)
        self._share_wanted = False
        self.share_nudge.hide()

    # ------------------------------------------------------------ 2026-11-03 card wall

    def _card_anchor(self, index: QModelIndex):
        """The card's rectangle in this page's coordinates (for the edit box)."""
        if not index.isValid():
            return None
        rect = self.listing.card_rect(index)
        if not rect.isValid():
            return None
        top_left = self.listing.viewport().mapTo(self, rect.topLeft())
        return QRect(top_left, rect.size())

    def _on_card_clicked(self, index: QModelIndex):
        """A plain click on a confirmed card edits it in place; Ctrl / Shift select."""
        if not index.isValid():
            return
        modifiers = QApplication.keyboardModifiers()
        if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
                        | Qt.KeyboardModifier.MetaModifier):
            return
        row = self._term_model.data_for_row(index.row())
        if row and row.get("status") == "confirmed" and row.get("raw"):
            anchor = self._card_anchor(index)
            self.listing.clearSelection()
            self.edit_mapping(row["raw"], anchor=anchor, members=self._member_rows(row))

    @glossary_write_errors
    def _on_card_action(self, index: QModelIndex):
        """The 收下 / 恢复 button painted on reference and hidden cards."""
        row = self._term_model.data_for_row(index.row()) if index.isValid() else None
        if row:
            self._run_row_action(row)

    def _sync_batch_switch(self):
        in_batch = bool(self.state.get("game")) and self._current_game_in_batch()
        blocked = self.use_game.blockSignals(True)
        self.use_game.setChecked(in_batch)
        self.use_game.blockSignals(blocked)
        self._refresh_in_use_badges()

    def _refresh_in_use_badges(self):
        enabled = set(getattr(self.owner, "_enabled_glossary_ids", lambda: ())() or ())
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            row = self.game_list.itemWidget(item)
            if isinstance(row, TermGameListRow):
                name = str(item.data(Qt.ItemDataRole.UserRole) or "")
                row.set_in_use(str(item.data(Qt.ItemDataRole.UserRole + 1) or self._game_identity(name)) in enabled)

    def _on_batch_switch(self, *_args):
        if self.use_game.isChecked():
            self.use_selected_game()
        elif self._current_game_in_batch():
            self.toggle_current_game_in_batch()
        self._sync_batch_switch()

    def _close_hosted(self):
        if not self.prepare_for_task():
            return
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

    def settle_first_frame(self):
        """The queued toolbar pass and every posted layout pass, before the page's picture is taken
        (2026-12-21; they ran a moment after it, and the header moved 4 px)."""
        from ..design.ui_motion import flush_layout_requests
        self.library_sidebar.fit()
        for _ in range(2):
            self.listing.executeDelayedItemsLayout()
            flush_layout_requests()

    def first_view_ready(self) -> bool:
        """A library is selected, its cards are there and every sidebar row has been counted."""
        if not self.game_list.count():
            return True
        if self.game_list.currentItem() is None or self._cards_pending():
            return False
        rows = (self.game_list.itemWidget(self.game_list.item(index)) for index in range(self.game_list.count()))
        return all(getattr(row, '_counted', True) for row in rows)

    def apply_ui_zoom(self, _factor):
        if hasattr(self, 'listing'):
            self.listing.request_layout('zoom')
            for index in range(self.game_list.count()):
                self.game_list.item(index).setSizeHint(self._row_size())
            self.library_sidebar.fit()

    @staticmethod
    def _row_size() -> QSize:
        return QSize(0, px(TermGameListRow.HEIGHT) + px(TermGameListRow.GAP))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'library_sidebar'):
            self.library_sidebar.fit()

    # ------------------------------------------------------------ 列表与刷新

    def add_game_item(self, game_name, select=False, *, library_id=None):
        game_name = self._canonical(game_name)
        if library_id is None:
            catalog = getattr(self.legacy, 'glossary_catalog', lambda: [])()
            matches = [row for row in catalog if self.legacy.runtime_game_identity(row['name']) == self.legacy.runtime_game_identity(game_name)]
            if len(matches) > 1:
                return None  # catalog adds each distinct stable ID below
        identity = str(library_id or self._game_identity(game_name))
        if not game_name or not identity:
            return None
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            if str(item.data(Qt.ItemDataRole.UserRole + 1) or self._game_identity(item.data(Qt.ItemDataRole.UserRole))) == identity:
                item.setData(Qt.ItemDataRole.UserRole, game_name)
                item.setData(Qt.ItemDataRole.UserRole + 1, identity)
                item.setText("")
                item.setToolTip(self._game_item_tooltip(game_name))
                row = self.game_list.itemWidget(item)
                if isinstance(row, TermGameListRow):
                    row.update_content(
                        game_name,
                        self._game_term_count(game_name, identity),
                        self._game_type_label(game_name, identity),
                        self._game_reference_count(game_name, identity),
                    )
                if select:
                    self.game_list.setCurrentItem(item)
                return item
        item = QListWidgetItem("")
        item.setData(Qt.ItemDataRole.UserRole, game_name)
        item.setData(Qt.ItemDataRole.UserRole + 1, identity)
        item.setToolTip(self._game_item_tooltip(game_name))
        item.setSizeHint(self._row_size())
        self.game_list.addItem(item)
        row = TermGameListRow(
            game_name,
            self._game_term_count(game_name, identity),
            self._game_type_label(game_name, identity),
            self._game_reference_count(game_name, identity),
            parent=self.game_list,
        )
        row.clicked.connect(lambda target=item: self._library_clicked(target))
        row.menu_requested.connect(lambda pos, target=item: self._show_game_menu(target, pos))
        self.game_list.setItemWidget(item, row)
        if select:
            self.game_list.setCurrentItem(item)
        return item

    def _library_stats(self, game_name, library_id=None):
        identity = str(library_id or self._library_key(game_name))
        if identity not in self._library_stats_cache:
            stats = library_stats(self.legacy, identity, self._index_spec(game_name, identity),
                                  lambda: self._references(game_name), indexing=self._index_requested)
            if stats is None:
                return {"confirmed":"…", "reference":"…"}
            self._library_stats_cache[identity] = stats
        return self._library_stats_cache[identity]

    def _game_term_count(self, game_name, library_id=None):
        if self._building_game_index:
            return '…'
        return self._library_stats(game_name, library_id)['confirmed']

    def _game_reference_count(self, game_name, library_id=None):
        if self._building_game_index:
            return '…'
        return self._library_stats(game_name, library_id)['reference'] if game_name else 0

    def sidebar_count_steps(self):
        """Count the libraries one per step, before the page is seen (2026-12-21).

        User: the term library looks different when entered and when loaded. The counts were made
        only on the visible page, one library every 100 ms: 正在统计… became a number row by row."""
        deadline = time.monotonic() + 3.0
        while self._sidebar_count_cursor < self.game_list.count():
            if self._row_build_running or self._index_building:
                if time.monotonic() > deadline:
                    return                       # a very large library: the visible page goes on
                yield True                       # waiting for a worker
                continue
            self._fill_sidebar_count()
            yield

    def _fill_next_sidebar_count(self):
        if not self.isVisible(): return
        if self._row_build_running or self._index_building:
            self._sidebar_counts_timer.start()
            return
        if self._sidebar_count_cursor >= self.game_list.count(): return
        self._fill_sidebar_count()
        self._sidebar_counts_timer.start()

    def _fill_sidebar_count(self):
        item = self.game_list.item(self._sidebar_count_cursor)
        self._sidebar_count_cursor += 1
        name = str(item.data(Qt.ItemDataRole.UserRole) or '')
        identity = str(item.data(Qt.ItemDataRole.UserRole + 1) or self._game_identity(name))
        row = self.game_list.itemWidget(item)
        if isinstance(row, TermGameListRow):
            stats = self._library_stats(name, identity)
            row.update_content(name, stats['confirmed'], self._game_type_label(name, identity), stats['reference'])

    def _game_type_label(self, game_name, library_id=None):
        content_type = getattr(
            self.legacy, "learned_content_type", lambda _name: "game"
        )(library_id or self._library_key(game_name))
        return self._type_labels().get(content_type, translate("其它内容", current_language()))

    def _game_item_text(self, game_name):
        return str(game_name)

    def _game_item_tooltip(self, game_name):
        type_labels = self._type_labels()
        current_type = getattr(self.legacy, "learned_content_type", lambda _name: "game")(game_name)
        return (
            f"{type_labels.get(current_type, translate('其它内容', current_language()))}\n"
            + str(tr('记住了 {count} 个词', count=self._library_stats_cache.get(self._library_key(game_name), {}).get('confirmed', '…')))
        )

    def _refresh_game_item_counts(self):
        enabled = set(getattr(self.owner, "_enabled_glossary_ids", lambda: ())() or ())
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            name = str(item.data(Qt.ItemDataRole.UserRole) or "")
            identity = str(item.data(Qt.ItemDataRole.UserRole + 1) or self._game_identity(name))
            if not name:
                continue
            item.setText("")
            item.setToolTip(self._game_item_tooltip(name))
            row = self.game_list.itemWidget(item)
            if isinstance(row, TermGameListRow):
                stats = self._library_stats_cache.get(identity, {})
                row.update_content(
                    name,
                    stats.get('confirmed', '…'),
                    self._game_type_label(name, identity),
                    stats.get('reference', '…'),
                )
                row.set_in_use(identity in enabled)
        self._sidebar_count_cursor = 0
        self._sidebar_counts_timer.start()

    @staticmethod
    def _schedule_search(field, timer, apply):
        if field.isModified():
            timer.start()
        else:
            timer.stop()
            apply(field.text())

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
        from twobyteasr.design.ui_widgets import category_label

        raw = reference_category_label(str(item.get('category') or '其他').strip())
        label = category_label(raw)
        # Real libraries may introduce categories beyond the composer defaults.
        return raw if label == '其他' and raw.casefold() not in {'other', '其他', '其它'} else label

    def _unified_term_rows(self, game_name=None, mappings=None) -> list[dict]:
        """Merge learned mappings and builtin references into one row universe.

        来源/状态/启用是三个概念：来源标签可叠加（内置参考 + 已确认），
        状态列表达参考/已确认/已隐藏，是否用于本批由底部开关控制。
        VII 轮：仅差包裹引号的条目（「11号」vs「「11号」」）按归一键合并，
        别名与主词相同（席德（别名 席德））不再重复展示。
        """
        game_name = self.state['game'] if game_name is None else game_name
        if not game_name:
            return []
        mappings = (self.state.get('mappings') or []) if mappings is None else mappings
        from .multilingual_terms import read_concepts
        return cards_from_sources(mappings, self._references(game_name), read_concepts(self.legacy, self._library_key(game_name)))

    @staticmethod
    def _member_rows(row: dict) -> list[dict]:
        return list(row.get("members") or [row])

    def _mapping_count(self):
        if self._card_index is not None:
            return self._card_index.info["mapping_count"]
        return len(self.state.get("mappings") or [])

    def _known_stats(self):
        """The current library's counts from the last time it was counted (the sidebar shows them)."""
        stats = self._library_stats_cache.get(self._library_key()) if self.state.get('game') else None
        return stats if stats and isinstance(stats.get('confirmed'), int) else None

    def _cards_pending(self) -> bool:
        """This library's cards are still being made or indexed on a worker."""
        return bool(self._row_build_state is not None or self._index_requested and self._card_index is None
                    or self.__dict__.get('_waiting_index_conflicts'))

    def _show_preparing(self):
        """2026-12-21 (user: numbers change a moment after entering): counts known from before are
        shown at once and stay; 正在准备术语… only for a library that was never counted."""
        stats = self._known_stats()
        if stats is None:
            bind_text(self.selected_stats, '正在数…')
        else:
            self._show_library_stats(stats)

    def _term_stats(self) -> dict[str, int]:
        if self._card_index is not None:
            return self._card_index.info["stats"]

        # 2026-11-18: while a large library's rows are prepared off the GUI
        # thread, reuse the rows that preparation started from (same data
        # state) instead of merging them a second time (40-70 ms).
        building = self.__dict__.get('_row_build_rows')
        if (building is not None and self._row_build_state is not None
                and building[0] is self._row_build_state and self._term_data_state() == building[0]):
            rows = building[1]
        else:
            rows = self._unified_term_rows()
        return count_cards(group_rows(rows))

    @staticmethod
    def _conflict_targets(libraries, conflicts, library_id):
        from .terminology import conflict_card_targets
        return conflict_card_targets(libraries, conflicts, library_id)

    def _card_has_conflict(self, row):
        """Project resolver conflicts onto existing cards without changing status."""
        if self._term_conflict_library != self._library_key():
            return False
        if row.get('concept'):
            from .multilingual_terms import is_confirmed
            targets = {str(name.get('name', '')).casefold()
                       for name in row['concept'].get('names', {}).values()
                       if is_confirmed(name) and name.get('correction_enabled', True)}
        elif row.get('status') == 'confirmed':
            targets = {str(row.get('target', '')).casefold()}
        else:
            return False
        return bool(targets.intersection(self._term_conflicts))

    def _confirm_reference_rows(self, rows, *, library_key=None):
        references = [dict(row.get('reference') or {}, name=(row.get('reference') or {}).get('name') or row.get('source', ''))
                      for row in rows if row.get('status') == 'reference']
        count = self.legacy.confirm_reference_terms(library_key or self._library_key(), references)
        if count:
            self._notify_library_changed()
            self.refresh_current_game()
        return count

    def _index_spec(self, name, library):
        return index_spec(self.legacy, name, library)

    def _watch_index_file(self):
        from PySide6.QtCore import QFileSystemWatcher
        if not hasattr(self, "_learned_watcher"):
            self._learned_watcher = QFileSystemWatcher(self)
            self._learned_watcher.fileChanged.connect(self._external_library_changed)
        path = str(self.legacy.LEARNED_TERMS_PATH)
        if path not in self._learned_watcher.files() and Path(path).is_file():
            self._learned_watcher.addPath(path)

    def _external_library_changed(self, _path):
        from .query_index import forget_source_hashes
        forget_source_hashes()
        self._watch_index_file()
        if self._index_requested and self.isVisible():
            spec = self._index_spec(self.state["game"], self._library_key())
            if spec != self._index_requested:
                self.legacy._LEARNED_PAYLOAD_VIEW["key"] = None
                self._notify_library_changed()
                self.refresh_current_game()

    def _select_index(self, game, library):
        from .query_index import CardIndex
        spec = self._index_spec(game, library)
        if not spec or self._index_failure == spec:
            self._card_index = self._index_requested = None
            return False
        if spec == self._index_requested:
            return True
        self._index_requested = spec
        self._watch_index_file()
        self._card_index = CardIndex.open(*spec)
        self._filter_key = None
        if self._card_index:
            return True
        if getattr(getattr(self._term_model._rows, "reader", None), "library", None) != library:
            self._term_model.set_data([])
        self.listing.setEnabled(False)
        # Resolve legacy reference sources on their owning thread. Workers
        # receive plain data and never change the current recognition game.
        self._builtin_cache[game] = self.builtin_for_game(game)
        self._builtin_entry_cache.pop(game,None)
        references = self._reference_entries_for_game(game)
        self._index_queued = spec, game, references
        self._start_index()
        return True

    def _start_index(self):
        if self._index_building or not self._index_queued:
            return
        (path, library, stamp), game, references = self._index_queued
        self._index_queued = None
        self._index_building = True
        legacy, signal = self.legacy, self._index_ready
        def work():
            from hashlib import sha256
            from .query_index import rebuild, source_stamp
            from .multilingual_terms import library_entry
            from .query_index import index_source
            try:
                source = Path(legacy.LEARNED_TERMS_PATH)
                data = source.read_bytes() if source.is_file() else b'{}'
                key, entry = library_entry(legacy, library, json.loads(data.decode("utf-8-sig")))
                cards, count = index_source(legacy, key or library, entry, references, reference_cards)
                rebuild(path, library, stamp, sha256(data).hexdigest(), cards, count,
                        lambda: source_stamp(legacy,game,library)[0] == stamp)
                error = None
            except Exception as exc:
                error = str(exc)
            try:
                signal.emit((path,library,stamp),error)
            except RuntimeError:
                pass
        threading.Thread(target=work,name="term-query-index",daemon=True).start()

    def _receive_index(self, spec, error):
        self._index_building = False
        if spec == self._index_requested:
            self._index_requested = None
            if error:
                self._index_failure = spec
            self.refresh_current_game()
        self._start_index()

    def refresh_learned(self):
        if self._filter_running:
            self._filter_pending = True
            return
        self._filter_running = True
        try:
            self._apply_term_filter()
        finally:
            self._filter_running = False
            if self._filter_pending:
                self._filter_pending = False
                QTimer.singleShot(0, self.refresh_learned)
        if self.__dict__.get('_library_change') is not None:
            QTimer.singleShot(0, self, self._release_library_change)   # the rest of this refresh first

    def _prepare_term_rows(self, data_state, rows):
        if self._row_build_state is not None and data_state == self._row_build_state:
            return
        self._row_generation += 1
        generation = self._row_generation
        self._row_build_state = data_state
        self._row_build_rows = (data_state, rows)
        # One running preparation and one replacement, never an unbounded queue.
        self._row_build_queued = (generation, data_state, rows)
        self.listing.setEnabled(False)
        self._show_preparing()
        self._start_term_rows()

    def _start_term_rows(self):
        if self._row_build_running or self._row_build_queued is None: return
        generation, state, rows = self._row_build_queued
        self._row_build_queued = None
        self._row_build_running = True
        signal = self._term_rows_prepared
        group = group_rows
        def work():
            try:
                result = (deepcopy(state), rows, deepcopy(group(rows)))
            except Exception as exc:
                result = exc
            try: signal.emit(generation, result)
            except RuntimeError: pass
        threading.Thread(target=work, name='term-row-preparation', daemon=True).start()

    def _receive_term_rows(self, generation, result):
        self._row_build_running = False
        if generation == self._row_generation:
            self._row_build_state = None
            self.listing.setEnabled(True)
            if isinstance(result, Exception):
                bind_text(self.selected_stats, '术语读取失败，请重新选择词库')
            elif result[0] == self._term_data_state():
                self._term_rows_cache = result
                self._rows_prepared_async = True
                self._filter_key = None
                if self.isVisible() or getattr(self, '_entry_signature', None) is None:   # the first showing is prepared
                    self.refresh_learned()
                    self._show_library_stats(self._card_stats)
                    QTimer.singleShot(100, self, self.refresh_learning_suggestions)
        self._start_term_rows()

    def _apply_term_filter(self):
        """Populate the unified term table (learned + builtin references)."""
        import time as _t
        _t_rows0 = _t.perf_counter()
        game_name = self.state["game"]
        self._term_model.set_language(current_language())
        query = self.search.text().strip().lower()
        reader = self._card_index
        if self._index_requested and reader is None:
            return
        if reader is not None and self._batch_request_key and self._batch_request_key[1] and self._batch_request_key not in self._batch_summary_cache:
            self._waiting_index_conflicts = True
            self.listing.setEnabled(False)
            self._show_preparing()
            return
        if reader is not None:
            if self.__dict__.pop('_waiting_index_conflicts', False):
                self.listing.setEnabled(True)
            info = reader.info
            categories = info["categories"]
            rows = info["stats"]["total"]
            cards = None
        else:
            data_state = self._term_data_state()
            if self._term_rows_cache is None or data_state != self._term_rows_cache[0]:
                if self._row_build_state is not None and data_state == self._row_build_state:
                    return   # these rows are being prepared already (_prepare_term_rows)
                rows = self._unified_term_rows() if game_name else []
                if len(rows) > 1000:
                    self._prepare_term_rows(self._term_data_state(), rows)
                    return
                cards = group_rows(rows)
                self._rows_prepared_async = False
                self._term_rows_cache = (deepcopy(self._term_data_state()), rows, cards)
                self._filter_key = None
                if self._diagnostics is not None:
                    self._diagnostics['rows_built'] += 1
            _, rows, cards = self._term_rows_cache
            # 分类筛选（保持当前选择，重建列表）
            categories = sorted({str(row.get("category", "")) for row in rows if row.get("category")})
        # 「skill」 and 「技能」 are one category to the user: one entry, which finds both.
        names: dict[str, list[str]] = {}
        for category in categories:
            names.setdefault(category_name(category), []).append(category)
        self._category_names = names
        current_category = str(self.filter_category.currentData() or "")
        existing_categories = [
            str(self.filter_category.itemData(index) or "")
            for index in range(self.filter_category.count())
        ]
        if existing_categories != ["", *names]:
            self.filter_category.blockSignals(True)
            self.filter_category.clear()
            self.filter_category.addItem(tr("全部分类"), "")
            for category in names:
                self.filter_category.addItem(tr(category), category)
            category_index = self.filter_category.findData(current_category)
            self.filter_category.setCurrentIndex(max(0, category_index))
            self.filter_category.blockSignals(False)
        stored = names.get(str(self.filter_category.currentData() or ""), [""])
        category_filter = stored[0] if len(stored) == 1 else tuple(stored)
        status_filter = str(self.filter_status.currentData() or "")
        display_language = self.term_display_language.currentData() if hasattr(self, 'term_display_language') else ''
        language_filter = self.term_language_filter.currentData() if hasattr(self, 'term_language_filter') else ''
        self.listing.set_translation_line(bool(display_language))
        from .multilingual_terms import translation_state
        if display_language and reader is None:
            presentation_key = (id(cards), display_language)
            if getattr(self, '_language_cards_key', None) != presentation_key:
                from .multilingual_terms import card_rows
                self._language_cards = [card_rows([r['concept']], display_language)[0] if r.get('concept') else r for r in cards]
                self._language_cards_key = presentation_key
            cards = self._language_cards
        key = (self._library_key(), query, category_filter, status_filter, current_language(), reader.revision if reader else id(cards), display_language, language_filter,
               self._term_conflicts if reader and self._term_conflict_library == self._library_key() else None)
        if key == self._filter_key:
            return
        self._filter_key = key
        if self._diagnostics is not None:
            self._diagnostics['filtered'] += 1
        if reader:
            reader.set_conflicts(self._term_conflicts if self._term_conflict_library == reader.library else frozenset())
            items_for_model = reader.query(query,category_filter,status_filter,display_language,language_filter)
            self._card_stats = dict(info["stats"], conflict=reader.conflict_count)
        else:
            items_for_model = []
            self._card_stats = count_cards(cards)
            self._card_stats['conflict'] = sum(self._card_has_conflict(row) for row in cards)
            for row in cards:
                if row.get('concept'):
                    if language_filter == 'missing' and (not display_language or display_language in row['languages']): continue
                    if language_filter == 'has' and display_language and display_language not in row['languages']: continue
                    if language_filter == 'pending' and (
                            translation_state(row['concept'], display_language) not in ('pending', 'candidate')
                            if display_language else not row.get('pending_languages')): continue
                if query and query not in str(row.get("searchable", "")):
                    continue
                if category_filter and not set(stored) & set(row.get('categories', [str(row.get("category", ""))])):
                    continue
                if status_filter == 'conflict':
                    if not self._card_has_conflict(row):
                        continue
                elif status_filter and str(row.get("status", "")) != status_filter:
                    continue
                items_for_model.append(row)
        if game_name:
            self._library_stats_cache[self._library_key()] = dict(self._card_stats)
        self._refresh_nod_strip()
        self._name_wall()
        _t_model0 = _t.perf_counter()
        view_context = (self._library_key(), query, category_filter, status_filter,
                        display_language, language_filter)
        same_view = view_context == getattr(self, '_term_view_context', None)
        position = self.listing.capture_position() if same_view else None
        if not same_view:
            self.listing.cancel_position_restore()
        self._term_view_context = view_context
        selection = self.listing.selectionModel()
        selected = ([self.listing._position_key(self._term_model.data_for_row(i.row()))
                     for i in selection.selectedRows(0)] if reader and same_view else [])
        changed = (self._term_model.set_page(items_for_model) if reader else
                   self._term_model.set_data(items_for_model, prepared=True))
        if selected:
            from PySide6.QtCore import QItemSelectionModel
            for row in self._term_model.positions(selected).values():
                selection.select(self._term_model.index(row,0), QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        if changed and position is not None:
            self.listing.retain_position(position)
        if changed and self._diagnostics is not None:
            self._diagnostics['results_applied'] += 1
        _t_model1 = _t.perf_counter()
        from .multilingual_terms_ui import update_pending
        update_pending(self, cards, display_language, counts=info if reader else None)
        self._name_filter()
        has_rows = len(items_for_model) > 0
        # Keep the resident view shown while data is prepared. Its empty
        # overlay avoids repeated view hide/show and layout work on filtering.
        self.listing.setVisible(True)
        # 空态区分：完全没词 vs 筛选后没词
        self.listing_empty.setVisible(not has_rows)
        if rows:
            bind_text(self.listing_empty_title, '没找到这样的词')
            bind_text(self.listing_empty_label, '换个字再找，或者把分类改回「全部分类」。')
            self.start_cards.hide()
        else:
            bind_text(self.listing_empty_title, '这本还没有词' if game_name else '还没有词')
            bind_text(self.listing_empty_label, '在上面的框里写一个，或者把整篇攻略贴进去。不想自己写，也可以：')
            self.start_cards.show()
            self.listing_empty_web.setVisible(bool(game_name))
        _t_rows1 = _t.perf_counter()
        try:
            if GUI_PROFILE_ENABLED:
                print(f"[perf] Term rows model_set ~{int((_t_model1-_t_model0)*1000)}ms  total_refresh_learned ~{int((_t_rows1-_t_rows0)*1000)}ms  shown={len(items_for_model)}")
        except Exception:
            pass
        self.update_remove_action()

    def _term_data_state(self):
        game = self.state['game']
        return (self._library_key(), self.state['mappings'], self.state['builtin_names'],
                self._builtin_cache.get(game), self._builtin_entry_cache.get(game))

    def refresh_learning_suggestions(self):
        if self._card_index is not None:
            self.learning_panel.refresh_async()
        else:
            self.learning_panel.refresh()

    # ------------------------- unified table bulk actions -------------------------

    def _selected_rows_by_status(self) -> dict[str, list[dict]]:
        result: dict[str, list[dict]] = {}
        for idx in self.listing.selectionModel().selectedRows(0):
            card = self._term_model.data_for_row(idx.row())
            for row in self._member_rows(card) if card else ():
                status = str(row.get("status", ""))
                if status == "confirmed" and row.get("raw") is None:
                    continue
                result.setdefault(status, []).append(row)
        return result

    @glossary_write_errors
    def confirm_selected_references(self):
        """把所选内置参考加入已确认（from==to 的用户确认映射）。"""
        game_name = self.state.get("game", "")
        if not game_name:
            return
        rows = self._selected_rows_by_status().get("reference", [])
        added = self._confirm_reference_rows(rows)
        if added:
            self._show_toast(tr('已确认 {value0} 条参考词条。', value0=added))
        elif rows:
            self._show_toast("所选参考已在已确认词条中。")

    @glossary_write_errors
    def hide_selected_references(self):
        """隐藏/恢复所选参考词：隐藏词不再进入识别弱候选，也不会被更新复活。"""
        game_name = self.state.get("game", "")
        if not game_name:
            return
        by_status = self._selected_rows_by_status()
        setter = getattr(self.legacy, "set_reference_terms_hidden", None)
        if setter is None:
            self._show_toast("当前版本不支持隐藏参考词条。")
            return
        hidden_count = 0
        restored_count = 0
        to_hide = [
            str((row.get("reference") or {}).get("name") or row.get("source") or "")
            for row in by_status.get("reference", [])
        ]
        to_restore = [
            str((row.get("reference") or {}).get("name") or row.get("source") or "")
            for row in by_status.get("hidden", [])
        ]
        to_hide = [name for name in to_hide if name.strip()]
        to_restore = [name for name in to_restore if name.strip()]
        if to_hide:
            hidden_count = setter(game_name, to_hide, True) or 0
        if to_restore:
            restored_count = setter(game_name, to_restore, False) or 0
        if hidden_count or restored_count:
            self._notify_library_changed()
            self._builtin_cache.pop(game_name, None)
            self._builtin_entry_cache.pop(game_name, None)
            self.refresh_current_game()
            self._refresh_game_item_counts()
            message = []
            if hidden_count:
                message.append(f"已隐藏 {hidden_count} 条")
            if restored_count:
                message.append(f"已恢复 {restored_count} 条")
            self._show_toast("；".join(message) + "。")
        elif to_hide or to_restore:
            self._show_toast("没有可更改的参考词条。")

    def prepare_game_data(self, game_name):
        """Read a library's stores before its first display (2026-11-18).

        Fills the caches refresh_current_game reads first (confirmed mappings,
        built-in names and reference entries) while the page is still hidden,
        and records the learned-terms stamp it compares, so a change made in
        between still reloads everything, as on any later visit.
        """
        game_name = str(game_name or '')
        if game_name and self._index_spec(game_name, self._library_key(game_name)):
            return
        if not game_name or self._library_stamp_observed:
            return
        try:
            stat = Path(self.legacy.LEARNED_TERMS_PATH).stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except (AttributeError, OSError):
            stamp = None
        self._library_read_stamp = stamp
        self._library_stamp_observed = True
        library_id = self._library_key(game_name)
        if library_id not in self._mappings_cache:
            self._mappings_cache[library_id] = getattr(
                self.legacy, "user_confirmed_mappings_for_game", self.legacy.learned_mappings_for_game,
            )(library_id) or []
        if game_name not in self._builtin_cache:
            self._builtin_cache[game_name] = self.builtin_for_game(game_name)
        self._reference_entries_for_game(game_name)

    def refresh_current_game(self):
        from .query_index import file_read_snapshot
        self._entry_signature = None
        with file_read_snapshot():
            self._refresh_current_game()

    def refresh_on_entry(self):
        """Keep a resident view only while its data, language and batch choices still match."""
        from .query_index import batch_summary_key, file_read_snapshot, source_stamp
        game = self.state.get('game')
        if not game or not hasattr(self.legacy, 'GAME_PROFILES_PATH'):
            self.refresh_current_game()
            return
        with file_read_snapshot():
            library = self._library_key(game)
            terms = getattr(self.owner, 'terms', None)
            try:
                stamp, _ = source_stamp(self.legacy, game, library)
                _, batch = batch_summary_key(self.legacy, (None, library, stamp),
                    tuple(self.owner._enabled_glossary_ids()), terms is None or terms.isChecked(), current_language())
            except OSError:
                self.refresh_current_game()
                return
            signature = (game, library, stamp, batch)
            previous = getattr(self, '_entry_signature', None)
            if previous == (signature, self._batch_revision) and not self._index_failure:
                return
            if previous and previous[0][:2] == signature[:2] and previous[0][2] != stamp:
                self._notify_library_changed()
                self._library_stamp_observed = False
            self._refresh_current_game()
            self._entry_signature = signature, self._batch_revision

    def _refresh_current_game(self):
        import time as _t
        _t0 = _t.perf_counter()
        try:
            stat = Path(self.legacy.LEARNED_TERMS_PATH).stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
        except (AttributeError, OSError):
            stamp = None
        if self._library_stamp_observed and stamp != self._library_read_stamp:
            # Home additions and imports can mutate the same store while this
            # resident page is hidden; keep filters/scroll but reject old rows.
            self._notify_library_changed()
        self._library_read_stamp = stamp
        self._library_stamp_observed = True
        game_name = self.state["game"]
        library_id = self._library_key(game_name)
        self._sync_ai_note_button()
        self._set_selected_header(game_name)
        # P0-5: MUST profile real timings for "点击 原神 → 650 条首次显示".
        # Segments (as requested): click handler, disk read, JSON parse (if any inside legacy), library lookup,
        # model reset (state), row creation (model list), style/polish (delegate paint), first paint.
        t_click = getattr(self, "_term_click_ts", None)
        if GUI_PROFILE_ENABLED and t_click:
            print(f"[perf] Term click→handler ~{int((_t.perf_counter()-t_click)*1000)}ms game={game_name!r}")
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term switch start game={game_name!r} cached={'yes' if game_name in self._mappings_cache else 'no'}")
        t0 = _t.perf_counter()
        indexed = self._select_index(game_name, library_id)
        if indexed:
            self.state["mappings"] = []
        elif game_name:
            if library_id in self._mappings_cache:
                t_lookup0 = _t.perf_counter()
                self.state["mappings"] = self._mappings_cache[library_id]
                t_lookup1 = _t.perf_counter()
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term mappings cache hit {game_name!r} lookup~{int((t_lookup1-t_lookup0)*1000)}ms")
            else:
                t_disk0 = _t.perf_counter()
                raw = getattr(
                    self.legacy,
                    "user_confirmed_mappings_for_game",
                    self.legacy.learned_mappings_for_game,
                )(library_id)
                t_disk1 = _t.perf_counter()
                self.state["mappings"] = raw or []
                self._mappings_cache[library_id] = self.state["mappings"]
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term disk+parse {game_name!r} ~{int((t_disk1-t_disk0)*1000)}ms rows={len(self.state['mappings'])}")
                # "JSON parse" is inside legacy call for this baseline; we log disk+parse combined as requested.
            # model "reset" = state assignment above; now row creation (model) + paint below
            if game_name in self._builtin_cache:
                cached = self._builtin_cache[game_name]
                self.state["builtin_names"], self.state["loaded"] = cached[0], cached[1]
            else:
                t_b0 = _t.perf_counter()
                names, loaded, hidden = self.builtin_for_game(game_name)
                t_b1 = _t.perf_counter()
                self.state["builtin_names"], self.state["loaded"] = names, loaded
                self._builtin_cache[game_name] = (names, loaded, hidden)
                if GUI_PROFILE_ENABLED:
                    print(f"[perf] Term builtin load {game_name!r} ~{int((t_b1-t_b0)*1000)}ms")
        else:
            self.state["builtin_names"], self.state["loaded"] = [], []
        t_state = _t.perf_counter()
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term state+lookup ~{int((t_state-t0)*1000)}ms")
        if indexed:
            self._refresh_batch_bar(refresh_filter=False)
        # Now the visible "row creation" step: populate model (no QWidget per row)
        t_row0 = _t.perf_counter()
        self.refresh_learned()
        if not indexed and not self._row_build_running:
            self.refresh_learning_suggestions()
        t_row1 = _t.perf_counter()
        if GUI_PROFILE_ENABLED:
            print(f"[perf] Term row creation (model set) ~{int((t_row1-t_row0)*1000)}ms")
        if game_name:
            # An opened index answers for itself: _card_stats may still be the library shown before.
            self._show_library_stats(self._card_index.info['stats'] if self._card_index is not None else dict(
                getattr(self, "_card_stats", None) or (
                    {'confirmed': 0, 'reference': 0, 'hidden': 0} if self._row_build_running or self._index_requested else self._term_stats())))
        else:
            bind_text(self.selected_stats, '')
        if self._row_build_running or self._index_requested and self._card_index is None:
            self._show_preparing()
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
            self.filter_button,
            self.language_button,
            self.term_try_toggle,
            self.smart_build_button,
            self.export_terms,
            self.ai_history_button,
            self.name_completion_button,
            self.old_words_button,
        ):
            widget.setEnabled(enabled and (widget is not self.listing or not self._index_requested or self._card_index is not None))
        # AI 更新按钮语义由全局任务管理器推导（VII 轮）：切游戏不得把运行中任务刷没。
        self.use_game.setEnabled(enabled)
        if not indexed:
            self._sync_batch_switch()
        self.share_button.setEnabled(enabled and bool(self._mapping_count()))
        self.more_button.setEnabled(enabled)
        # 2026-10-25: built-in libraries can be deleted too (hidden; 新建词库 → 恢复 brings them back).
        protected = self._game_identity(game_name) in self.protected_game_ids
        self.delete_game_button.setEnabled(enabled)
        self.rename_game_button.setEnabled(enabled)
        bind_text(self.delete_game_button, translate('从列表删除这个自带词库；软件自带的内容不会被改动，以后可在「新建词库」里恢复' if protected else '删除当前游戏及其术语', current_language()), property='toolTip')
        if indexed:
            self._library_details_timer.start(0)
        else:
            self._refresh_batch_bar()
            self._refresh_library_details()
        keep = {self._library_key(), self.state.get('game','')}
        for cache, limit in ((self._mappings_cache,8), (self._builtin_cache,8),
                             (self._builtin_entry_cache,8), (self._library_stats_cache,64)):
            for key in list(cache):
                if len(cache) <= limit: break
                if key not in keep: cache.pop(key, None)

    def _refresh_library_details(self):
        if self._card_index is not None:
            self.refresh_learning_suggestions()
        self._ensure_task_manager()
        self._refresh_ai_update_buttons()
        self._refresh_game_item_counts()
        self._refresh_share_nudge()
        self._count_odd_words()

    def update_remove_action(self):
        by_status = self._selected_rows_by_status()
        confirmed_rows = by_status.get("confirmed", [])
        reference_rows = by_status.get("reference", [])
        hidden_rows = by_status.get("hidden", [])
        self.remove_terms.setEnabled(bool(confirmed_rows))
        if hasattr(self, "bulk_confirm"):
            self.bulk_confirm.setEnabled(bool(reference_rows))
        if hasattr(self, "bulk_hide"):
            bind_text(self.bulk_hide, '放回来' if hidden_rows and not reference_rows else '藏起来')
            self.bulk_hide.setEnabled(bool(reference_rows or hidden_rows))
        rows = len(self.listing.selectionModel().selectedRows(0)) if self.listing.selectionModel() else 0
        bar = getattr(self, "selection_bar", None)
        if bar is not None:
            bind_text(self.selection_label, '选了 {count} 个词', count=rows)
            self.bulk_confirm.setVisible(bool(reference_rows))
            self.bulk_hide.setVisible(bool(reference_rows or hidden_rows))
            self.remove_terms.setVisible(bool(confirmed_rows))
            bar.setVisible(rows > 0)
            if rows and hasattr(self.listing, "place_overlay"):
                self.listing.place_overlay()

    # ------------------------------------------------------------ 交互

    def select_game(self, current, _previous=None):
        # 2026-11-18 (user: switching word libraries should move too): the card wall's picture is
        # taken now and fades over the newly loaded library once it is in (next tick, below).
        from ..design.transitions import capture_region
        listing = getattr(self, 'listing', None)
        held = self.__dict__.get('_library_change')     # the library before was not on the page yet
        old_picture = held[1] if held is not None else (capture_region(listing, minimum=(80, 60))
                       if listing is not None and _previous is not None and current is not _previous else None)
        if old_picture is None and listing is not None and listing.isVisible() and _previous is not None:
            old_picture = listing.grab()                # without motion: held as it is, not faded
        game_name = str(current.data(Qt.ItemDataRole.UserRole)) if current else ""
        self.state["game"] = game_name
        self.state["library_id"] = str(current.data(Qt.ItemDataRole.UserRole + 1) or self._game_identity(game_name)) if current else ""
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        for combo in (self.filter_category, self.filter_status, self.term_language_filter):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self._name_filter()
        self._mark_chosen_library()
        # P0 perf: switch header instantly (<100ms feel), defer the 650-row table build.
        self._set_selected_header(game_name)
        self._odd_waiting = 0
        known = self._known_stats()
        self._card_stats = dict(known or {})
        if known is not None:
            # 2026-12-21: the sidebar has counted this library: its numbers are the final ones.
            self._show_library_stats(known)
        else:
            bind_text(self.selected_stats, '正在数…' if game_name else '')
        self._refresh_nod_strip()
        self.word_box.refresh()
        # Defer the real table + builtin list population to next tick for instant switch feel.
        # P0-5: record click->handler time here (select_game is the click handler for sidebar).
        import time as _t
        self._term_click_ts = _t.perf_counter()
        try:
            if GUI_PROFILE_ENABLED:
                print(f"[perf] Term select_game handler enter game={game_name!r}")
        except Exception:
            pass
        if old_picture is None:
            QTimer.singleShot(0, self.refresh_current_game)
            return

        def refresh_then_fade():
            self._hold_library_change(old_picture)
            self.refresh_current_game()
            QTimer.singleShot(0, self, self._release_library_change)
        QTimer.singleShot(0, refresh_then_fade)

    def _hold_library_change(self, picture):
        """The old cards' picture stays until the new library's cards are there, then fades once.

        2026-12-21: a library read on a worker was an empty wall for 0.1-0.3 s in between. Waited
        for at most ``PAGE_SETTLE_LIMIT_MS``, as for a page."""
        from shiboken6 import isValid
        from ..design import motion_tokens
        from ..design.transitions import PageCrossfade
        before = self.__dict__.get('_library_change')
        overlay = PageCrossfade(self.listing, picture)
        overlay.follow = True                        # the rows above the cards differ by library
        overlay.start(hold=True)
        if before is not None and isValid(before[0]):
            before[0].finish()
        self._library_change = overlay, picture
        QTimer.singleShot(motion_tokens.PAGE_SETTLE_LIMIT_MS, overlay, lambda: self._release_library_change(overlay))

    def _release_library_change(self, waited_for=None):
        held = self.__dict__.get('_library_change')
        if held is None or (waited_for is None and self._cards_pending()):
            return
        overlay, picture = held
        if waited_for is not None and waited_for is not overlay:
            return
        from shiboken6 import isValid
        from ..design.transitions import enabled, start_page_crossfade
        from ..design.ui_motion import flush_layout_requests
        self._library_change = None
        if isValid(overlay) and overlay.isVisible():
            self.listing.executeDelayedItemsLayout()     # its scroll bar is there or not from now on
            overlay.finish()
            flush_layout_requests()
            if enabled():
                start_page_crossfade(self.listing, picture)

    def apply_filter(self, _text=""):
        if self._diagnostics is not None:
            self._diagnostics['search_triggered'] += 1
        self.refresh_learned()
        if self._index_requested and (self._card_index is None or self.__dict__.get('_waiting_index_conflicts')):
            self._show_preparing()
            return
        if self.state["game"]:
            self._show_library_stats(dict(getattr(self, "_card_stats", None) or self._term_stats()))

    def search_diagnostics(self):
        return dict(counts=dict(self._diagnostics or {}), library=self._library_key(),
                    query=self.search.text(), result_count=self._term_model.rowCount(),
                    layout=self.listing.layout_diagnostics())

    AI_NOTE_TEMPLATES = (
        ('数学 / 理科科普', '这是数学科普内容。字幕里用 $…$ 写的是 LaTeX 数学公式（如 $x^2$、$\\frac{1}{2}$），'
                          '保持原样，不要改成中文读法；也不要把口语里的“x 的平方”擅自改写成公式。'
                          '数学名词按本术语库的写法统一，例如“谢尔宾斯基三角形”“帕斯卡三角形”。'),
        ('游戏实况', '这是游戏实况。选手、角色、技能名按本术语库统一；直播口语、语气词和玩笑保持原样，'
                   '不要改成书面语。不认识的外号先保留，不要硬套术语库里的名字。'),
    )

    def _sync_ai_note_button(self):
        button = getattr(self, 'ai_note_button', None)
        if button is None:
            return
        game = self.state.get("game", "")
        button.setEnabled(bool(game))
        note = getattr(self.legacy, "learned_content_note", lambda _id: "")(self._library_key()) if game else ""
        bind_text(button, '写给 AI 的说明（已写）' if note else '写给 AI 的说明')

    def edit_ai_note(self):
        """An in-page sheet: the note sent to AI with this library (ADR 0124)."""
        game = self.state.get("game", "")
        if not game:
            return
        from ..glossary.terminology import AI_NOTE_LIMIT
        from .glossary_library_sheet import NoteSheet
        if getattr(self, "_ai_note_sheet", None) is not None:
            self._ai_note_sheet.leave()
        library_id = self._library_key()

        def left():
            self._ai_note_sheet = None
        self._ai_note_sheet = NoteSheet(
            self, text=getattr(self.legacy, "learned_content_note", lambda _id: "")(library_id),
            templates=self.AI_NOTE_TEMPLATES, limit=AI_NOTE_LIMIT, left=left,
            keep=lambda text: self._save_ai_note(game, library_id, text))

    @glossary_write_errors
    def _save_ai_note(self, game, library_id, text):
        if not getattr(self.legacy, "set_learned_content_note", lambda *_args: False)(game, library_id, text):
            self._show_toast("说明没有保存，请检查文件写入权限。", 5000)
            return False
        self._notify_library_changed()
        self._sync_ai_note_button()
        self._show_toast("已经存好；AI 校对用这本词库时会带上这段说明" if text.strip() else "已清空给 AI 的说明", 2600)
        return True

    @glossary_write_errors
    def _rename_library(self, library_id, name):
        if getattr(self.legacy, "rename_learned_content", lambda *_args: False)(library_id, name):
            self.state.update({"game": name, "library_id": library_id})
            self.add_game_item(name, select=True, library_id=library_id)
            self._notify_library_changed()
            self.refresh_current_game()

    def delete_current_game(self):
        game_name = self.state["game"]
        if not game_name:
            return
        self._show_delete_game_confirm(game_name)

    def _show_game_menu(self, item, global_pos):
        """Right click on a library in the list: the same actions as 「⋯」 (2026-10-25)."""
        if item is None:
            return
        self.game_list.setCurrentItem(item)
        game_name = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not game_name:
            return
        menu = QMenu(self)
        menu.setObjectName("termGameMenu")
        menu.addAction(tr("改名字")).triggered.connect(lambda _=False: self.rename_current_game())
        menu.addAction(tr("存成文件")).triggered.connect(lambda _=False: self.export_current_library())
        menu.addSeparator()
        menu.addAction(tr("删掉这本")).triggered.connect(lambda _=False: self.delete_current_game())
        self._game_menu = menu
        menu.popup(global_pos)

    def _refresh_restore_builtin(self):
        names = list(getattr(self.legacy, "hidden_runtime_game_profile_names", lambda: [])())
        self.restore_builtin_popup.clear_items()
        for name in names:
            button = self.restore_builtin_popup.add_row(MenuRow(icon="fa5s.undo"))
            button.setText(name)
            button.clicked.connect(lambda _=False, value=name: self.restore_builtin_library(value))
        self.restore_builtin_button.setVisible(bool(names))
        bind_text(self.restore_builtin_button, '恢复自带词库（{count}）', count=len(names))

    @glossary_write_errors
    def restore_builtin_library(self, game_name):
        if not getattr(self.legacy, "unhide_runtime_game_profile", lambda _name: False)(game_name):
            self._show_toast("没能恢复这个词库，请检查文件写入权限。", 5000)
            return
        getattr(self.legacy, "migrate_user_verified_profile_terms", lambda: 0)()
        self._notify_library_changed()
        self.add_game_item(game_name, select=True)
        self.leave_new_library()
        self._refresh_restore_builtin()
        bind_text(self.owner.term_hint, '已恢复《{value0}》', value0=game_name)

    def _show_delete_game_confirm(self, game_name: str):
        """Ask before a library goes: how many own words go with it, and whether it can come back."""
        if getattr(self, "_del_game_sheet", None) is not None:
            self._del_game_sheet.leave()
        identity = self._library_key(game_name)
        own_terms = self._game_term_count(game_name, identity)
        question = '要删掉《{game_name}》吗？', dict(game_name=game_name)
        if identity in self.profile_game_ids:
            # Rows migrated from the built-in profile come back with it; only
            # the user's own rows are lost.
            own_terms = len({row.get("to") for row in getattr(self.legacy, "user_confirmed_mappings_for_game",
                                                              self.legacy.learned_mappings_for_game)(identity)
                             if row.get("verification") != "user_profile_migration"})
            # 2026-10-25: a built-in library is hidden, never edited; 新建词库 → 恢复 brings it back.
            question = '要删掉软件自带的《{game_name}》吗？', dict(game_name=game_name)
            detail = (('它不再出现在列表里，识别也不再用它。你自己加的 {count} 个词会一起删掉；软件自带的内容不会变，以后可以在「新建词库」→「恢复自带词库」里放回来。',
                       dict(count=own_terms)) if own_terms else
                      ('它不再出现在列表里，识别也不再用它。软件自带的内容不会变，以后可以在「新建词库」→「恢复自带词库」里放回来。', {}))
        else:
            detail = '里面的 {count} 个词会一起删掉，删掉后不能撤销。', dict(count=own_terms)

        def _confirm():
            identity = self._library_key(game_name)
            learned_deleted = getattr(
                self.legacy, "delete_learned_game", lambda _name: False
            )(identity)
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
                if it and str(it.data(Qt.ItemDataRole.UserRole + 1) or self._game_identity(it.data(Qt.ItemDataRole.UserRole) or it.text())) == identity:
                    self.game_list.takeItem(i)
                    break
            self.state["game"] = ""
            self.state["library_id"] = ""
            self._notify_library_changed()
            self._del_game_sheet.leave()
            if self.game_list.count():
                self.game_list.setCurrentRow(0)
            else:
                self.refresh_current_game()
            (bind_text(self.owner.term_hint, f'Deleted {game_name} and its terms') if current_language() == 'en' else (bind_text(self.owner.term_hint, '已删除《{value0}》及其术语', value0=game_name) if learned_deleted or profile_hidden else bind_text(self.owner.term_hint, '《{value0}》没有可删除的用户术语', value0=game_name)))

        def _left():
            self._del_game_sheet = self._del_game_dim = self._del_game_cleanup = None

        from .glossary_library_sheet import ConfirmSheet
        sheet = self._del_game_sheet = ConfirmSheet(self, question, detail, do=_confirm, left=_left)
        self._del_game_dim, self._del_game_cleanup = sheet.dim, sheet.leave
        sheet.installEventFilter(self)

    def _show_toast(self, text: str, ms: int = 1600):
        """Tiny warm toast over current view (no native dialog)."""
        try:
            t = bind_text(QLabel(self), text)
            t.setObjectName("termToast")
            from ..design.control_tokens import notice_qss
            t.setStyleSheet(notice_qss(_sheet_theme()))
            pr = self.rect()
            # One line while it fits: a wrapping label asks for a narrow, tall shape by itself.
            tw, th = t.sizeHint().width(), t.sizeHint().height()
            if tw > pr.width() - 64:
                t.setWordWrap(True)
                tw = pr.width() - 64
                th = t.heightForWidth(tw)
            t.setGeometry((pr.width() - tw)//2, pr.height() - th - 16, tw, th)
            t.show()
            t.raise_()
            QTimer.singleShot(ms, lambda: (t.hide(), t.deleteLater()))
        except Exception:
            pass

    def _show_association_sheet(self):
        """Explicit, generic alias association; no suggested hardcoded mappings."""
        if not self.prepare_for_task():
            return
        library_id = self._library_key()
        if not library_id:
            self._show_toast('请先选择要保存关联的词库。')
            return
        game_name = self.state['game']
        dialog = QDialog(self)
        from ..design.studio_theme import apply_secondary_surface_theme
        apply_secondary_surface_theme(dialog)
        dialog.setWindowTitle('确认别名关联')
        layout = QVBoxLayout(dialog)
        note = QLabel(f'保存到《{game_name}》。规范词保持已有拼写；新增拼写会作为独立词条保存。')
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        alias = QLineEdit()
        alias.setPlaceholderText('请输入字幕中实际出现的昵称或错词')
        target = QComboBox()
        target.setEditable(True)
        existing = self.legacy.learned_mappings_for_game(library_id)
        target.addItems(list(dict.fromkeys(str(row.get('to', '')) for row in existing if row.get('to'))))
        target.setCurrentText(self.term_try_expected.text().strip())
        form.addRow('别名 / 常见错词', alias)
        form.addRow('规范词（逐字保存）', target)
        layout.addLayout(form)
        preview = QLabel()
        preview.setWordWrap(True)
        layout.addWidget(preview)
        actions = QHBoxLayout()
        cancel = QPushButton('取消')
        save = QPushButton('确认关联并保存')
        actions.addWidget(cancel)
        actions.addWidget(save)
        layout.addLayout(actions)
        self.association_alias = alias
        self.association_target = target
        self.association_preview = preview
        self.association_save_button = save
        self.association_dialog = dialog
        proposed = []

        def update_preview(*_args):
            nonlocal proposed
            a, t = alias.text().strip(), target.currentText().strip()
            proposed = preview_term_import(json.dumps({'mappings': [
                {'from': t, 'to': t, 'category': '其他'}, {'from': a, 'to': t, 'category': '其他'}]
                }, ensure_ascii=False), self.legacy.learned_mappings_for_game(library_id))
            preview.setText('\n'.join(f"{row['from']} → {row['to']}：{row['reason']}" for row in proposed))
            save.setEnabled(bool(a and t) and all(row['status'] in {'ready', 'duplicate'} for row in proposed))

        @glossary_write_errors(owner=self)
        def submit():
            update_preview()
            if not save.isEnabled():
                return
            for row in proposed:
                if row['status'] == 'ready':
                    self.legacy.add_learned_mapping(library_id, row['from'], row['to'],
                        category=row['category'], origin='用户确认')
            self._notify_library_changed()
            self.refresh_current_game()
            dialog.accept()
            self.try_sentence()

        alias.textChanged.connect(update_preview)
        target.currentTextChanged.connect(update_preview)
        save.clicked.connect(submit)
        cancel.clicked.connect(dialog.reject)
        dialog.finished.connect(lambda *_args: setattr(self, 'association_dialog', None))
        update_preview()
        dialog.resize(600, dialog.sizeHint().height())
        dialog.open()
        alias.setFocus()

    # ------------------------- P0: Warm in-app Edit / Delete (no native black dialogs) -------------------------

    def _show_edit_sheet(self, mapping: dict, anchor: QRect | None = None, members: list[dict] | None = None):
        """Edit one term in a small card.

        2026-11-03: with ``anchor`` (the clicked card in page coordinates) the
        card opens on top of that term card and the page is not dimmed, so the
        pointer does not travel; a press outside, Esc or 取消 closes it.
        Without an anchor (MCP, audits) it is centred as before.  ``members``
        (the mapping rows of one card) edits the whole card: the correct
        spelling and every 「常被听成」 spelling, separated by 、.
        """
        game_name = self.state["game"]
        if not game_name:
            return
        source = str(mapping.get("from") or "")
        target = str(mapping.get("to") or "")
        current = target
        theme = _sheet_theme()

        # Local dim layer + card (child of this content so no new HWND).
        if getattr(self, "_edit_sheet", None) is not None:
            cleanup = getattr(self, "_edit_cleanup", None)
            if callable(cleanup):
                cleanup()
            else:
                self._edit_sheet.setParent(None)

        dim = PageDim(self, clear=anchor is not None)
        dim.setObjectName("termEditDim")
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termEditSheet")
        sheet.setStyleSheet(
            emphasis_qss(f"QFrame#termEditSheet {{ background:{theme.surface}; border:1.5px solid {theme.accent}; border-radius:14px; }}"
            f"QFrame#termEditSheet QLabel {{ background: transparent; border: 0; }}"
            f"QLabel#termEditLabel {{ color:{theme.text_muted}; font-size:12px; font-weight:600; }}"
            f"QLabel#termEditSource {{ color:{theme.text_muted}; font-size:12px; }}")
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        title_row = QHBoxLayout()
        title = bind_text(QLabel(), '修改「{term}」', term=current)
        title.setStyleSheet(emphasis_qss("font-weight:700; font-size:14px;"))
        title_row.addWidget(title)
        title_row.addStretch(1)
        source_note = bind_text(QLabel(), '来源：{origin}', origin=self._mapping_origin(mapping))
        source_note.setObjectName("termEditSource")
        title_row.addWidget(source_note)
        lay.addLayout(title_row)

        from PySide6.QtWidgets import QCheckBox, QGridLayout
        fields = QGridLayout()
        fields.setHorizontalSpacing(10)
        fields.setVerticalSpacing(4)
        term_edit = QLineEdit(current)
        bind_text(term_edit, '最终字幕使用的准确写法（大小写原样保留）', property='placeholderText')
        if members is not None:
            heard = list(dict.fromkeys(str(m.get("source")) for m in members if m.get("source") != m.get("target")))
            alias_edit = QLineEdit("、".join(heard))
            bind_text(alias_edit, '多个用顿号隔开；留空表示只帮识别写对', property='placeholderText')
        else:
            alias_edit = QLineEdit("" if source == target else source)
            bind_text(alias_edit, '识别常写错成什么；留空表示只帮识别写对', property='placeholderText')
        for column, (text, editor) in enumerate((("正确写法", term_edit), ("常被听成", alias_edit))):
            label = bind_text(QLabel(), text)
            label.setObjectName("termEditLabel")
            fields.addWidget(label, 0, column)
            fields.addWidget(editor, 1, column)
        lay.addLayout(fields)
        self.edit_canonical = term_edit
        self.edit_alias = alias_edit

        options = QHBoxLayout()
        options.setSpacing(10)
        cat = FramelessPopupCombo()
        for c in ("选手 ID", "人物", "角色", "Boss", "物品", "方块", "阵营", "地点", "模型", "技能", "事件", "其他"):
            cat.addItem(c, c)
        cur_cat = self._mapping_category(mapping) or "其他"
        idx = cat.findData(cur_cat)
        if idx < 0:
            cat.addItem(cur_cat, cur_cat)
            idx = cat.findData(cur_cat)
        cat.setCurrentIndex(idx)
        cat.setFixedWidth(116)
        self.edit_category = cat
        category_label = bind_text(QLabel(), '分类')
        category_label.setObjectName("termEditLabel")
        options.addWidget(category_label)
        options.addWidget(cat)
        options.addStretch(1)
        lay.addLayout(options)
        uses = QHBoxLayout()
        uses.setSpacing(14)
        correction = QCheckBox('用于校对／替换')
        emphasis = QCheckBox('用于字幕视觉强调')
        correction.setChecked(bool(mapping.get('correction_enabled', True)))
        emphasis.setChecked(bool(mapping.get('emphasis_enabled', False)))
        self.edit_correction_enabled, self.edit_emphasis_enabled = correction, emphasis
        uses.addWidget(correction)
        uses.addWidget(emphasis)
        uses.addStretch(1)
        lay.addLayout(uses)

        row = QHBoxLayout()
        delete = AnimatedButton("删除")
        delete.setObjectName("termDangerButton")
        bind_text(delete, '删除这条词', property='toolTip')
        self.edit_delete_button = delete
        row.addWidget(delete)
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        save = QPushButton("保存")
        self.edit_save_button = save
        save.setObjectName("workshopAction")
        save.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(save)
        lay.addLayout(row)

        def _place():
            pr = self.rect()
            if anchor is None:
                sw, sh = 480, max(sheet.sizeHint().height(), 220)
                sheet.setGeometry((pr.width() - sw)//2, max(40, (pr.height() - sh)//2 - 20), sw, sh)
                return
            sw = min(max(anchor.width() * 2 + 8, 400), 540, max(320, pr.width() - 16))
            sh = sheet.sizeHint().height()
            x = min(max(8, anchor.x()), max(8, pr.width() - sw - 8))
            y = anchor.y() if anchor.y() + sh <= pr.height() - 8 else max(8, anchor.bottom() - sh)
            sheet.setGeometry(x, y, sw, sh)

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
            self._edit_pending = None
            self._edit_submit = None
            self._edit_preview = None

        self._edit_sheet = sheet
        self._edit_dim = dim
        def _save_group():
            """One card = one correct spelling and every spelling heard as it."""
            new_target = term_edit.text().strip()
            aliases = list(dict.fromkeys(a.strip() for a in __import__("re").split(r"[、,，;；\n]+", alias_edit.text())
                                         if a.strip() and a.strip() != new_target))
            key = self._library_key(game_name)
            member_keys = {(m.get("source"), m.get("target")) for m in members}
            existing = [r for r in self.legacy.learned_mappings_for_game(key)
                        if (r.get("from"), r.get("to")) not in member_keys]
            category = str(cat.currentData() or "其他")
            category_changed = category != self._mapping_category(mapping)
            sources = {str(m.get("source")) for m in members}
            new_pairs = [(alias, new_target) for alias in aliases if alias not in sources]
            checked = validate_term_records([{"from": a, "to": t, "category": category} for a, t in new_pairs], existing)
            problems = [row["reason"] for row in checked if row["status"] in {"invalid", "conflict"}]
            if problems:
                self._show_toast("；".join(problems) + "；输入已保留。")
                return False
            correction_flag = correction.isChecked() if correction.isChecked() != bool(mapping.get("correction_enabled", True)) else None
            emphasis_flag = emphasis.isChecked() if emphasis.isChecked() != bool(mapping.get("emphasis_enabled", False)) else None
            removed = []
            for member in members:
                raw = member.get("raw") or {}
                old_source, old_target = str(member.get("source")), str(member.get("target"))
                if old_source == old_target:
                    new_source = new_target
                elif old_source in aliases:
                    new_source = old_source
                else:
                    removed.append((old_source, old_target))
                    continue
                member_category = category if category_changed else self._mapping_category(raw)
                if ((new_source, new_target) == (old_source, old_target) and not category_changed
                        and correction_flag is None and emphasis_flag is None):
                    continue
                if not self.legacy.edit_learned_mapping(
                        key, (old_source, old_target), new_source, new_target, category=member_category,
                        origin=self._mapping_origin(raw), correction_enabled=correction_flag,
                        emphasis_enabled=emphasis_flag):
                    bind_text(self.owner.term_hint, '修改后的术语已存在或内容为空')
                    self._show_toast(tr('「{value0}」没有改成功：修改后的术语已存在或内容为空。', value0=old_source))
                    return False
            if removed:
                self.legacy.delete_learned_mappings(key, removed)
            for alias, target_text in new_pairs:
                self.legacy.add_learned_mapping(key, alias, target_text, category=category, origin="手动")
            _cleanup()
            self._notify_library_changed()
            self._mappings_cache.pop(game_name, None)
            self._builtin_entry_cache.pop(game_name, None)
            self.refresh_current_game()
            return True

        @glossary_write_errors(owner=self)
        def _save():
            val = term_edit.text().strip()
            if not val:
                self._show_toast('规范词不能为空；输入已保留。')
                return False
            if members is not None:
                return _save_group()
            new_target = val
            new_source = alias_edit.text().strip() or val
            if (new_source, new_target) == (source, target) and (cat.currentData() or "其他") == self._mapping_category(mapping) and correction.isChecked() == bool(mapping.get("correction_enabled", True)) and emphasis.isChecked() == bool(mapping.get("emphasis_enabled", False)):
                _cleanup()
                return True
            ok = self.legacy.edit_learned_mapping(
                self._library_key(game_name), (source, target), new_source, new_target,
                category=str(cat.currentData() or "其他"), origin=self._mapping_origin(mapping),
                correction_enabled=correction.isChecked(), emphasis_enabled=emphasis.isChecked())
            if not ok:
                # keep simple; surface via owner hint
                bind_text(self.owner.term_hint, '修改后的术语已存在或内容为空')
                return False
            _cleanup()
            self._notify_library_changed()
            self._mappings_cache.pop(game_name, None)
            self._builtin_entry_cache.pop(game_name, None)
            self.refresh_current_game()
            return True

        def _cancel():
            _cleanup()

        def _delete():
            key = (source, target)
            _cleanup()
            if members is not None:
                self._show_delete_confirm((target, target), keys=[(str(m.get("source")), str(m.get("target")))
                                                                  for m in members])
            else:
                self.delete_mapping(key)

        save.clicked.connect(_save)
        cancel.clicked.connect(_cancel)
        delete.clicked.connect(_delete)
        term_edit.returnPressed.connect(_save)
        alias_edit.returnPressed.connect(_save)
        from PySide6.QtGui import QKeySequence, QShortcut
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), sheet)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(_cancel)
        # A press outside closes it — but not the second press of the
        # double-click that may have opened it.
        import time as _time
        opened_at = _time.monotonic()
        dim.pressed.connect(lambda: _cancel() if _time.monotonic() - opened_at
                            >= QApplication.doubleClickInterval() / 1000 else None)

        # keep refs so we can close on resize etc.
        self._edit_cleanup = _cleanup
        if members is not None:
            initial = (alias_edit.text(), term_edit.text(), cat.currentData(), correction.isChecked(), emphasis.isChecked())
            self._edit_pending = lambda: (alias_edit.text(), term_edit.text(), cat.currentData(),
                                          correction.isChecked(), emphasis.isChecked()) != initial
            self._edit_preview = lambda: (f"《{game_name}》：{term_edit.text().strip()}"
                                          + (f"（听成 {alias_edit.text().strip()}）" if alias_edit.text().strip() else ""))
        else:
            self._edit_pending = lambda: ((alias_edit.text().strip() or term_edit.text().strip(), term_edit.text().strip(),
                cat.currentData() or '其他', correction.isChecked(), emphasis.isChecked()) != (source, target, self._mapping_category(mapping), bool(mapping.get('correction_enabled', True)), bool(mapping.get('emphasis_enabled', False))))
            self._edit_preview = lambda: f"《{game_name}》：{alias_edit.text().strip() or term_edit.text().strip()} → {term_edit.text().strip()}"
        self._edit_submit = _save

    def _show_delete_confirm(self, key, keys: list | None = None):
        """Small warm delete confirm, replacing QMessageBox.question.

        ``keys`` (2026-11-03): every mapping of one card, deleted together."""
        game_name = self.state["game"]
        if not game_name:
            return
        source, target = key
        label = target if source == target else f"{source} → {target}"
        keys = list(keys or [key])

        if getattr(self, "_del_sheet", None) is not None:
            self._del_sheet.leave()

        def _confirm():
            self.legacy.delete_learned_mappings(self._library_key(game_name), keys)
            self._notify_library_changed()
            self._del_sheet.leave()
            self.refresh_current_game()

        def _left():
            self._del_sheet = self._del_dim = self._del_cleanup = None

        from .glossary_library_sheet import ConfirmSheet
        sheet = self._del_sheet = ConfirmSheet(self, ('要删掉「{label}」吗？', dict(label=label)), do=_confirm, left=_left)
        self._del_dim, self._del_cleanup = sheet.dim, sheet.leave
        sheet.installEventFilter(self)

    def edit_mapping(self, mapping: dict, anchor: QRect | None = None, members: list[dict] | None = None):
        if mapping.get('concept_id'):
            from .multilingual_terms_ui import open_editor
            open_editor(self, mapping['concept_id'])
            return
        self._show_edit_sheet(mapping, anchor=anchor, members=members)

    def delete_mapping(self, key):
        self._show_delete_confirm(key)

    @glossary_write_errors
    def remove_selected_terms(self):
        """Delete user-confirmed mappings; builtin reference rows revert to 参考 status.

        2026-12-10: one write for the whole selection, and 撤销 on the toast puts it back
        (``term_batch.record_edit``)."""
        from .term_batch import record_edit
        selected = [self._term_model.data_for_row(i.row()) for i in self.listing.selectionModel().selectedRows(0)]
        identities = [card.get('concept_id') for card in selected if card and card.get('concept_id')]
        if identities:
            # Deleting is undoable now: only a term with names in several languages still asks.
            several = any(len((card.get('concept') or {}).get('names') or {}) > 1 for card in selected if card)
            if not several or QMessageBox.question(self, '删除概念词条', f'删除所选 {len(identities)} 个词条及其所有语言名称？') == QMessageBox.StandardButton.Yes:
                from .multilingual_terms import delete_concepts
                from .multilingual_terms_ui import refresh
                reader = self._card_index
                source_hash = reader.source_hash() if reader else None
                library = self._library_key()
                _count, edit = record_edit(self.legacy, [library], lambda: delete_concepts(
                    self.legacy, library, identities, source_hash=source_hash), action='delete',
                    names=[str(card.get('target') or '') for card in selected if card and card.get('concept_id')])
                refresh(self)
                self._offer_term_undo(edit, tr('已删除 {count} 个词条。', count=len(identities)))
            return
        game_name = self.state["game"]
        if not game_name:
            return
        keys, names = [], []
        for card in selected:
            for rd in self._member_rows(card) if card else ():
                if rd.get("status") == "confirmed" and rd.get("raw"):
                    st = (rd.get("source"), rd.get("target"))
                    if st[0] and st[1]:
                        keys.append(st)
                        names.append(st[1])
        library = self._library_key(game_name)
        if not keys:
            return
        removed, edit = record_edit(self.legacy, [library], lambda: self.legacy.delete_learned_mappings(library, keys),
                                    action='delete', names=names)
        if removed:
            self._notify_library_changed()
            self.refresh_current_game()
            self._offer_term_undo(edit, tr('已删除 {count} 个词条。', count=len(set(names))))

    # 2026-12-10: undo on the term library page --------------------------------------------
    def _offer_term_undo(self, edit, text):
        """A toast with 撤销 for a batch edit (``term_batch.TermBatchEdit``); 12 s, or until the next one."""
        if not edit:
            return
        self._term_batch_undo = edit
        old = getattr(self, 'term_undo_toast', None)
        if old is not None:
            old.hide()
            old.deleteLater()
        toast = QFrame(self)
        toast.setObjectName("termUndoToast")
        theme = _sheet_theme()
        toast.setStyleSheet(f"QFrame#termUndoToast {{ background:{theme.surface_elevated}; border:1px solid {theme.border};"
                            f" border-radius:12px; }} QLabel {{ color:{theme.text}; background:transparent; }}")
        row = QHBoxLayout(toast)
        row.setContentsMargins(14, 6, 6, 6)
        row.setSpacing(10)
        label = bind_text(QLabel(), text)
        row.addWidget(label)
        undo = QPushButton(tr('撤销'))
        undo.setObjectName('termAccentButton')
        undo.clicked.connect(self.undo_term_batch)
        row.addWidget(undo)
        self.term_undo_toast, self.term_undo_button = toast, undo
        toast.adjustSize()
        rect = self.rect()
        toast.move((rect.width() - toast.width()) // 2, rect.height() - toast.height() - 18)
        toast.show()
        toast.raise_()
        QTimer.singleShot(12000, lambda t=toast: getattr(self, 'term_undo_toast', None) is t and self._close_undo_toast())

    def _close_undo_toast(self):
        toast = getattr(self, 'term_undo_toast', None)
        self.term_undo_toast = None
        if toast is not None:
            toast.hide()
            toast.deleteLater()

    @glossary_write_errors
    def undo_term_batch(self):
        edit = getattr(self, '_term_batch_undo', None)
        self._close_undo_toast()
        if edit is None:
            return
        self._term_batch_undo = None
        edit.undo(self.legacy)
        self._notify_library_changed()
        self.refresh_current_game()
        self._show_toast(tr('已撤销。'))

    # 2026-12-10: a list pasted into the one-line box, or a file / text dropped on the page ------
    # 2026-12-10: 可疑词条 of the current library --------------------------------------------
    def suspicious_library_terms(self):
        """``[(LibraryTerm, reason texts)]`` of the current library's own enabled terms that may
        pollute it (``term_batch.term_word_reasons``); cached per file state."""
        from .term_batch import lexicon_ready, reason_texts, term_word_reasons
        from .term_editing import library_terms
        from .terminology import snapshot_glossaries
        key = self._library_key() if self.state.get("game") else ''
        if not key:
            return []
        try:
            stat = os.stat(self.legacy.LEARNED_TERMS_PATH)
            stamp = (key, stat.st_mtime_ns, stat.st_size, lexicon_ready())
        except OSError:
            stamp = (key, None, None, lexicon_ready())
        held = getattr(self, '_suspicious_library', None)
        if held is not None and held[0] == stamp:
            return held[1]
        found = []
        for record in library_terms(snapshot_glossaries(self.legacy, [key])):
            if record.builtin or not record.enabled:
                continue
            reasons = term_word_reasons(record.canonical, record.aliases)
            if reasons:
                found.append((record, reason_texts(reasons)))
        self._suspicious_library = (stamp, found)
        return found

    # P0-5: action handlers for the table (no per-row QWidgets)
    def _on_table_double_click(self, idx: QModelIndex):
        if not idx.isValid():
            return
        rd = self._term_model.data_for_row(idx.row()) if hasattr(self, "_term_model") else None
        if rd and rd.get("raw") and getattr(self, "_edit_sheet", None) is None:
            self.edit_mapping(rd["raw"], anchor=self._card_anchor(idx), members=self._member_rows(rd))

    @glossary_write_errors
    def _on_table_clicked(self, idx: QModelIndex):
        if not idx.isValid():
            return
        # Only react on the 操作 column (col 4) for the row's primary action.
        if idx.column() != 4:
            return
        rd = self._term_model.data_for_row(idx.row()) if hasattr(self, "_term_model") else None
        if rd:
            self._run_row_action(rd)

    def _run_row_action(self, rd: dict):
        """The row's primary action: edit a confirmed term, 收下 a reference, 恢复 a hidden one."""
        if rd.get('concept_id'):
            from .multilingual_terms_ui import open_editor
            open_editor(self, rd['concept_id']); return
        status = str(rd.get("status", ""))
        if status == "confirmed" and rd.get("raw"):
            self.edit_mapping(rd["raw"], members=rd.get("members"))
        elif status == "reference":
            # 确认单条参考（from==to 用户确认映射）
            game_name = self.state.get("game", "")
            reference = rd.get("reference") or {}
            name = str(reference.get("name") or rd.get("source") or "").strip()
            if game_name and name and self._confirm_reference_rows([rd]):
                self._show_toast(tr('已确认「{value0}」。', value0=name))
        elif status == "hidden":
            game_name = self.state.get("game", "")
            name = str((rd.get("reference") or {}).get("name") or rd.get("source") or "")
            setter = getattr(self.legacy, "set_reference_terms_hidden", None)
            if game_name and name and setter and setter(game_name, [name], False):
                self._notify_library_changed()
                self._builtin_cache.pop(game_name, None)
                self._builtin_entry_cache.pop(game_name, None)
                self.refresh_current_game()
                self._show_toast(tr('已恢复「{value0}」。', value0=name))

    def show_official_dictionary(self):
        from .official_dictionary_ui import open_official_dictionary

        def changed():
            from .multilingual_terms_ui import refresh
            refresh(self)
            self._notify_owner_library_changed()
        self._official_dictionary_dialog = open_official_dictionary(
            self, legacy=self.legacy, library_id=self._library_key(), library_name=str(self.state.get('game', '')),
            on_change=changed)
        return self._official_dictionary_dialog

    def show_knowledge_base(self):
        from .knowledge_base_ui import open_knowledge_base
        self._knowledge_base_dialog = open_knowledge_base(self)
        return self._knowledge_base_dialog

    def show_import_dialog(self, *, mapping_mode=False):
        """P0: Warm hosted import sheet inside TermLibrary content (no native SpringDialog)."""
        game_name = self.state["game"]
        if not game_name:
            return
        library_id = self._library_key(game_name)

        # Avoid stacking multiple import sheets
        if hasattr(self, "_import_sheet") and self._import_sheet is not None:
            self._import_sheet.raise_()
            self.import_editor.setFocus()
            return

        dim = PageDim(self)
        dim.setObjectName("termImportDim")
        dim.show()
        dim.raise_()

        sheet = QFrame(self)
        sheet.setObjectName("termImportSheet")
        sheet.setStyleSheet(
            f"QFrame#termImportSheet {{ background:{_sheet_theme().surface}; border:1px solid {_sheet_theme().border}; border-radius:12px; }}"
        )
        sheet.setAutoFillBackground(True)

        lay = QVBoxLayout(sheet)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        title = bind_text(QLabel(), '批量导入术语｜{game_name}', game_name=game_name)
        title.setStyleSheet(emphasis_qss("font-weight:700; font-size:14px;"))
        lay.addWidget(title)

        mode = QComboBox()
        mode.addItem('普通术语（保留完整多词名称）', False)
        mode.addItem('快捷纠错 / 批量映射（别名 → 规范词）', True)
        mode.setCurrentIndex(1 if mapping_mode else 0)
        self.import_mode = mode
        lay.addWidget(mode)
        hint = QLabel('快捷映射支持 →、->、=>、两侧有空格的 -、Tab 或两个词之间的空格。多词名称请用引号或明确分隔符；名称内连字符不会自动拆分。可直接编辑下表，冲突不会静默覆盖。')
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        lay.addWidget(hint)
        # 2026-12-10: the ways a pasted list may be written (term_batch.parse_term_paste_line).
        formats = bind_text(QLabel(), '一行一个：规范词 ／ 误识 → 规范词 ／ 误识=规范词 ／ 规范词，别名，别名 ／ '
                                      '规范词：别名、别名 ／ 规范词（别名）／ 甲、乙、丙；也可以把文件拖进来')
        formats.setWordWrap(True)
        formats.setObjectName("muted")
        lay.addWidget(formats)
        self.import_formats = formats
        mode.currentIndexChanged.connect(lambda _i: formats.setVisible(not mode.currentData()))
        formats.setVisible(not mapping_mode)

        # 2026-11-16: files (any encoding, CSV / Excel / JSON), drop, AI 整理, one game of a multi-game JSON.
        from .term_import_ui import ImportEditor, attach_sources
        editor = ImportEditor()
        sources = attach_sources(self, lay, editor, game_name)
        self.import_sources = sources
        editor.setTabChangesFocus(False)
        bind_text(editor, '别名 -> 规范词\n"多词别名" "多词规范词"\n也可以把 CSV / Excel 文件拖进来，或贴一段百科后按「AI 整理」',
                  property='placeholderText')
        lay.addWidget(editor, 1)
        table = QTableWidget(0, 4)
        table.setColumnCount(5)
        table.setHorizontalHeaderLabels(['行', '别名 / 常见错词', '规范写法 / 最终输出', '分类', '预览与结果'])
        table.verticalHeader().hide()
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in (1, 2, 4):
            table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        lay.addWidget(table, 2)
        self.import_table = table
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setMaximumHeight(70)
        lay.addWidget(preview)
        self.import_editor = editor
        self.import_preview = preview

        row = QHBoxLayout()
        # 2026-12-10: rows that tend to pollute the library (one character, everyday words) are
        # flagged and left out unless this is ticked.
        risky_box = QCheckBox()
        risky_box.setObjectName("termImportRisky")
        risky_box.hide()
        self.import_risky = risky_box
        row.addWidget(risky_box)
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("workshopSecondary")
        do_imp = QPushButton("确认导入可用项")
        self.import_save_button = do_imp
        do_imp.setObjectName("workshopAction")
        row.addWidget(cancel)
        row.addWidget(do_imp)
        lay.addLayout(row)

        def _place():
            pr = self.rect()
            sw = min(920, max(340, pr.width() - 48))
            sh = min(720, max(400, pr.height() - 60))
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
            self._import_pending = None
            self._import_submit = None
            self._import_cleanup = None
            self._import_from_box = False

        self._import_sheet = sheet
        self._import_dim = dim

        def _pick_category(target, category):
            # 2026-11-30: one choice settles every row of that term (its aliases too).
            records = [dict(row) for row in self._import_rows]
            for record in records:
                if record.get('to') == target and record.get('category_pending'):
                    record['category'] = category
                    record.pop('category_pending', None)
            _render_rows(records)

        def _render_rows(rows):
            from .ai_term_text import FIXED_CATEGORIES
            self._import_rows = rows
            table.blockSignals(True)
            table.setRowCount(len(rows))
            for index, record in enumerate(rows):
                table.removeCellWidget(index, 3)
                pending = bool(record.get('category_pending'))
                reason = record['reason'] + (
                    tr('；分类待确认（AI 写的是「{value0}」）', value0=record.get('category_label', ''))
                    if pending else '')
                if record.get('risk'):
                    reason = '⚠ ' + tr('可疑：{reasons}', reasons=record['risk']) + '；' + reason
                for column, value in enumerate((record.get('line', index+1), record['from'], record['to'],
                                                record.get('category', '其他'), reason)):
                    item = QTableWidgetItem(str(value))
                    if column in (0, 3, 4):
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setToolTip(record.get('raw', '') + '\n' + reason)
                    table.setItem(index, column, item)
                if pending and record['status'] == 'ready':
                    combo = QComboBox()
                    combo.addItem(tr('选分类…'), '')
                    for category in FIXED_CATEGORIES:
                        combo.addItem(tr(category), category)
                    combo.currentIndexChanged.connect(
                        lambda _i, box=combo, target=record['to']:
                            box.currentData() and _pick_category(target, box.currentData()))
                    table.setCellWidget(index, 3, combo)
            table.blockSignals(False)
            risky = sum(row['status'] == 'ready' and bool(row.get('risk')) for row in rows)
            fresh = sum(row['status'] == 'ready' for row in rows) - risky
            known = sum(row['status'] == 'duplicate' for row in rows)
            waiting = len({row['to'] for row in rows if row.get('category_pending') and row['status'] == 'ready'})
            summary = tr('可导入 {value0} · 已有 {value1} · 分类待确认 {value2}',
                         value0=fresh, value1=known, value2=waiting)
            # 2026-12-10: conflicts, unreadable lines and rows that may pollute are counted too.
            conflicts = sum(row['status'] == 'conflict' for row in rows)
            invalid = sum(row['status'] == 'invalid' for row in rows)
            if conflicts or invalid or risky:
                summary += ' · ' + tr('冲突 {conflicts} · 无法识别 {invalid} · 可疑 {risky}',
                                      conflicts=conflicts, invalid=invalid, risky=risky)
            preview.setPlainText(summary + '\n' + '\n'.join(
                f"第{row.get('line', index+1)}行：{row['from']} → {row['to']}｜{row.get('category', '其他')}｜{row['reason']}"
                + (f"｜⚠ {row['risk']}" if row.get('risk') else '')
                for index, row in enumerate(rows)))
            bind_text(risky_box, '也导入 {count} 条可疑词条（只有一个字或是常用词，容易把正常的话改错）', count=risky)
            risky_box.setVisible(bool(risky))
            do_imp.setEnabled(bool(fresh) or (bool(risky) and risky_box.isChecked()))

        def _preview():
            nonlocal preview_digest
            preview_digest = digest(self.legacy.LEARNED_TERMS_PATH)
            try:
                _render_rows(preview_term_import(editor.toPlainText(), self.legacy.learned_mappings_for_game(library_id),
                    mapping_mode=bool(mode.currentData()), game=sources.selected_game()))
            except (ValueError, TypeError) as exc:
                self._import_rows = []
                table.setRowCount(0)
                preview.setPlainText("导入格式无效：" + str(exc))
                do_imp.setEnabled(False)
        def _edited(item):
            if item.column() not in (1, 2):
                return
            records = [dict(row) for row in self._import_rows]
            record = records[item.row()]
            record['from'] = table.item(item.row(), 1).text().strip()
            record['to'] = table.item(item.row(), 2).text().strip()
            record.pop('parse_error', None)
            _render_rows(mark_risky(validate_term_records(records, self.legacy.learned_mappings_for_game(library_id))))
        from .term_batch import add_terms, mark_risky
        table.itemChanged.connect(_edited)
        risky_box.toggled.connect(lambda _on: _render_rows(self._import_rows))
        editor.textChanged.connect(_preview)
        mode.currentIndexChanged.connect(_preview)
        sources.games.currentIndexChanged.connect(_preview)
        from ..storage.guarded_publish import digest
        preview_digest = None
        _preview()

        @glossary_write_errors(owner=self)
        def _save():
            added = 0
            # Finish an in-cell edit, then recheck the exact reviewed rows at
            # the real store. Re-parsing here would silently discard edits.
            table.clearFocus()
            QApplication.processEvents()
            _render_rows(mark_risky(validate_term_records(self._import_rows,
                                                          self.legacy.learned_mappings_for_game(library_id))))
            include_risky = risky_box.isChecked()
            ready = [r for r in self._import_rows if r["status"] == "ready" and (include_risky or not r.get('risk'))]
            if not ready:
                self._show_toast('没有可保存的新增内容；请检查逐行预览。')
                return False
            skipped = len(self._import_rows) - len(ready)
            # 2026-12-10: the same reviewed write, now with 撤销 (term_batch.add_terms).
            edit = add_terms(self.legacy, library_id, ready, expected=preview_digest, include_risky=include_risky)
            added = edit.count
            if self.__dict__.get('_import_from_box'):
                self.word_box.clear()
            _cleanup()
            self._notify_library_changed()
            self.refresh_current_game()
            (bind_text(self.owner.term_hint, f'Imported {added} terms into {game_name}') if current_language() == 'en' else bind_text(self.owner.term_hint, '已批量导入 {value0} 条术语到《{value1}》', value0=added, value1=game_name))
            if skipped:
                self.owner.term_hint.setText(self.owner.term_hint.text() + f"；跳过 {skipped} 条重复或冲突")
            self._offer_term_undo(edit, tr('已导入 {count} 条到《{game}》。', count=added, game=game_name)
                                  + (tr('（跳过 {count} 条重复、冲突或可疑）', count=skipped) if skipped else ''))
            return True

        def _cancel():
            _cleanup()

        do_imp.clicked.connect(_save)
        cancel.clicked.connect(_cancel)
        sheet.installEventFilter(self)
        self._import_cleanup = _cleanup
        self._import_pending = lambda: bool(editor.toPlainText().strip())
        self._import_submit = _save

    def open_glossary_hub(self):
        """The 「线上词库」 tab (the redesign replaced the hub sheet)."""
        self.show_page("hub")

    def open_glossary_submit(self):
        from .glossary_hub_ui import open_submit_sheet
        open_submit_sheet(self)

    def export_current_library(self):
        from PySide6.QtWidgets import QFileDialog
        game = self.state.get('game', '')
        if not game:
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出术语库", f"{game}-术语库.json", "JSON (*.json)")
        if path:
            self._export_library_to(path)

    @glossary_write_errors
    def _export_library_to(self, path):
        library_id = self._library_key()
        from .multilingual_terms import export_library
        data = export_library(self.legacy, library_id)
        Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        self._show_toast("已导出完整多语言名称、候选、规则与概念关联。")

    def use_selected_game(self):
        game_name = self.state["game"]
        if not game_name:
            return
        self._use_library(self._library_key(), game_name)
        self._notify_library_changed()
        self.refresh_current_game()

    def _use_library(self, identity, game_name):
        """The next recognition uses this library too."""
        enabled = list(self.owner._enabled_glossary_ids())
        if identity and identity not in enabled:
            enabled.append(identity)
        self.owner.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
        self.owner.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled
        self.owner.game_box.setCurrentText(game_name)
        self.owner.terms.setChecked(True)
        self.legacy.save_runtime_game_history(game_name)
        self.owner._save_glossary_settings()
        bind_text(self.owner.term_hint, '已选择《{name}》', name=game_name)

    def _current_game_in_batch(self) -> bool:
        game_name = self.state["game"]
        if not game_name:
            return False
        identity = self._library_key()
        return bool(identity) and identity in self.owner._enabled_glossary_ids()

    def _refresh_batch_bar(self, *, refresh_filter=True):
        enabled_ids = tuple(self.owner._enabled_glossary_ids())
        terms_widget = getattr(self.owner, 'terms', None)
        terms_active = terms_widget is None or terms_widget.isChecked()
        def stamp(name):
            try:
                value = Path(getattr(self.legacy, name, '')).stat()
                return value.st_mtime_ns, value.st_size
            except OSError:
                return None
        cache = None
        if self._index_requested is not None:
            from .query_index import batch_summary_key
            cache = batch_summary_key(self.legacy, self._index_requested, enabled_ids, terms_active, current_language())
        key = (enabled_ids, terms_active, self._library_key(), self.state.get('game', ''),
               self._batch_revision, current_language(),
               None if cache else stamp('LEARNED_TERMS_PATH'), None if cache else stamp('GAME_PROFILES_PATH'), cache)
        previous_key = self._batch_request_key
        self._batch_request_key = key
        cached = self._batch_summary_cache.get(key)
        if cached is None and cache and key != previous_key:
            from .query_index import read_batch_summary
            cached = read_batch_summary(cache)
            if cached is not None:
                self._batch_summary_cache[key] = cached
                if len(self._batch_summary_cache) > 8:
                    self._batch_summary_cache.pop(next(iter(self._batch_summary_cache)))
        if previous_key != key:
            self.batch_warning.hide()
        if previous_key != key and cached is None:
            self._term_conflicts = frozenset()
            self._term_conflict_library = self._library_key()
            self._filter_key = None
            if refresh_filter:
                self.apply_filter()
        if cached is not None:
            self._apply_batch_summary(key, cached, refresh_filter=refresh_filter)
        elif self._batch_queued is None or self._batch_queued != key:
            # 2026-12-21: looking at another library does not change what this batch uses.
            if self.__dict__.get('_batch_shown') != (enabled_ids, terms_active, current_language()):
                bind_text(self.use_game, '正在数会用到的词…', property='toolTip')
            self._batch_queued = key
            QTimer.singleShot(0 if key[-1] else 500, self, self._start_batch_summary)
        self.use_game.setEnabled(bool(self.state['game']))
        self._sync_batch_switch()

    def _start_batch_summary(self):
        if self._batch_running or self._batch_queued is None: return
        key, self._batch_queued = self._batch_queued, None
        self._batch_running = True
        legacy, signal, cancel = self.legacy, self._batch_summary_ready, self._summary_cancel
        def work():
            try:
                from .terminology import GlossarySnapshot, snapshot_glossaries
                from .summary_process import source_request, process_request
                enabled, active, current_id = key[:3]
                request = source_request(legacy,enabled,active,current_id) if key[-1] else None
                if request is not None:
                    result = process_request(request,cancel)
                else:
                    snapshot = snapshot_glossaries(legacy, enabled if active else ())
                    from .summary_process import summarize
                    same = active and enabled == (current_id,)
                    snapshots = [snapshot]
                    if current_id and not same:
                        current = next((lib for lib in snapshot.libraries if lib.id == current_id), None)
                        snapshots.append(GlossarySnapshot((current,)) if current else snapshot_glossaries(legacy, (current_id,)))
                    # Tiny summaries finish in a few milliseconds; only the large
                    # regex/index build needs a separate interpreter and its GIL.
                    term_count = sum(len(library.terms) for item in snapshots for library in item.libraries)
                    summaries = [item.summary() for item in snapshots] if term_count <= 800 else summarize(snapshots, cancel)
                    summary = summaries[0]
                    current_summary = summary if same else summaries[1] if len(summaries)>1 else {}
                    conflicts = [*summary.get('conflicts', ()), *current_summary.get('conflicts', ())]
                    current_libraries = snapshots[-1].libraries
                    current_summary = dict(current_summary, conflict_card_targets=self._conflict_targets(
                        current_libraries, conflicts, current_id))
                    result = ([item.name for item in snapshot.libraries], summary, current_summary)
                if key[-1]:
                    from .query_index import batch_summary_key, source_stamp, write_batch_summary
                    path = key[-1][0]
                    stamp, _ = source_stamp(legacy,key[3],current_id)
                    if batch_summary_key(legacy,(path,current_id,stamp),enabled,active,key[5]) == key[-1]:
                        write_batch_summary(key[-1], result)
            except Exception as exc:
                result = exc
            try: signal.emit(key, result)
            except RuntimeError: pass
        threading.Thread(target=work, name='term-batch-summary', daemon=True).start()

    def _receive_batch_summary(self, key, result):
        self._batch_running = False
        if not isinstance(result, Exception):
            self._batch_summary_cache[key] = result
            while len(self._batch_summary_cache) > 8:
                self._batch_summary_cache.pop(next(iter(self._batch_summary_cache)))
            if key == self._batch_request_key:
                self._apply_batch_summary(key, result)
        elif key == self._batch_request_key:
            self._batch_shown = ()
            bind_text(self.use_game, '识别时会用到几个词，现在数不出来；再打开这一页就会重数', property='toolTip')
        if self._batch_queued == key: self._batch_queued = None
        self._start_batch_summary()

    def _apply_batch_summary(self, key, result, *, refresh_filter=True):
        if key != self._batch_request_key:
            return
        enabled_ids, terms_active, library_id, game = key[:4]
        names, summary, current_summary = result
        # The current library is useful even when it is not enabled for this
        # batch. Cross-library conflicts belong only to participating libraries.
        targets = frozenset(current_summary.get('conflict_card_targets', ()))
        if targets != self._term_conflicts or library_id != self._term_conflict_library or self.__dict__.get('_waiting_index_conflicts'):
            self._term_conflicts = targets
            self._term_conflict_library = library_id
            self._filter_key = None
            if refresh_filter:
                self.apply_filter()
        from .selection_feedback import SelectionFeedback
        self._batch_shown = enabled_ids, terms_active, current_language()
        if not enabled_ids:
            bind_text(self.use_game, '现在一本都没选，识别时不会用词库', property='toolTip')
        elif not terms_active:
            bind_text(self.use_game, '「使用词库」在首页关着，选了也不会用', property='toolTip')
        else:
            info = SelectionFeedback.from_summary(summary, legacy=self.legacy)
            bind_text(self.use_game, '识别时会用：{names}\n{summary}', property='toolTip',
                      names='、'.join(names), summary=info.description())
        warn = bool(terms_active and library_id in enabled_ids and current_summary
                    and not current_summary['effective_terms'])
        if warn:
            browsed = SelectionFeedback.from_summary(current_summary, legacy=self.legacy)
            message = (tr('这本还没有词，打开了也用不上。先在上面的框里写几个，或让 AI 上网找。')
                       if browsed.empty else browsed.description())
            bind_text(self.batch_warning, message)
        self.batch_warning.setVisible(warn)

    def toggle_current_game_in_batch(self):
        game_name = self.state["game"]
        if not game_name:
            return
        identity = self._library_key()
        if not identity:
            return
        enabled = list(self.owner._enabled_glossary_ids())
        if identity in enabled:
            enabled = [item for item in enabled if item != identity]
            (bind_text(self.owner.term_hint, f'Removed {game_name} from this batch') if current_language() == 'en' else bind_text(self.owner.term_hint, '已从本批移除《{value0}》', value0=game_name))
        else:
            enabled.append(identity)
            (bind_text(self.owner.term_hint, f'Added {game_name} to this batch') if current_language() == 'en' else bind_text(self.owner.term_hint, '已将《{value0}》加入本批', value0=game_name))
        self.owner.legacy.RUNTIME_SETTINGS.setdefault("glossary", {})
        self.owner.legacy.RUNTIME_SETTINGS["glossary"]["enabled_glossary_ids"] = enabled
        self.owner._save_glossary_settings()
        self._notify_library_changed()
        self._refresh_batch_bar()

    def copy_web_ai_prompt(self):
        """Copy the web ChatGPT / Gemini glossary prompt for the current game (2026-11-30)."""
        from .ai_term_text import build_web_ai_prompt
        game_name = self.state.get("game") or ""
        QApplication.clipboard().setText(build_web_ai_prompt(game_name))
        self._show_toast("提示词复制好了：贴到 ChatGPT 或 Gemini 的网页里问，把它的回答整段贴进上面的框", 4200)

    def open_smart_build(self):
        game_name = self.state["game"]
        if not game_name:
            return
        # P0: host inside ModalHost (no new native window). Content at final size; backdrop fade only.
        content = SmartGlossaryDialog(self.owner, game_name, self.owner._modal_host.body if hasattr(self.owner, "_modal_host") else self, library_id=self._library_key())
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
            from twobyteasr.design.main_ui_dialogs import SpringDialog
            host = SpringDialog(self)
            bind_text(host, '智能建词｜{game_name}', property='windowTitle', game_name=game_name)
            lay = QVBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(content, 1)
            host.resize(980, 720)
            host.show()
            QTimer.singleShot(0, self.refresh_current_game)

    # ------------------------- AI 联网更新（game-term-search Skill） -------------------------

    def _refresh_ai_choices(self):
        """填充 AI 服务/模型选择器：跟随全局 + 各已配置服务（复用现有凭证）。"""
        from .glossary_skill_ui import list_ai_services
        from ..i18n_widgets import add_combo_item

        settings = self.legacy.RUNTIME_SETTINGS
        services = list_ai_services(settings)
        current_service = str(self.ai_service_combo.currentData() or "")
        self.ai_service_combo.blockSignals(True)
        self.ai_service_combo.clear()
        self.ai_service_combo.addItem("跟随全局校对 AI", "")
        for service in services:
            label = tr(service["label"])
            if not service["ready"]:
                label = tr("{service}（未配置）", service=label)
            elif not service["search"]:
                label = tr("{service}（无联网）", service=label)
            add_combo_item(self.ai_service_combo, label, service["service"])
        self.ai_service_combo.blockSignals(False)
        if current_service:
            index = self.ai_service_combo.findData(current_service)
            if index >= 0:
                self.ai_service_combo.setCurrentIndex(index)
        self._on_ai_service_changed()

    def _on_ai_service_changed(self, *_args):
        """换服务 → 填充该服务可用模型目录（不发起网络请求）。"""
        from ..providers.llm_config import active_service_values, resolved_service_values

        settings = self.legacy.RUNTIME_SETTINGS
        service_id = str(self.ai_service_combo.currentData() or "")
        previous_model = str(self.ai_model_combo.currentText() or "")
        values = (
            active_service_values(settings)
            if not service_id
            else resolved_service_values(settings, service_id)
        )
        models = [str(model) for model in values.get("models", ()) if str(model).strip()]
        self.ai_model_combo.blockSignals(True)
        self.ai_model_combo.clear()
        model = str(values.get("model") or "")
        for candidate in ([model] if model else []) + [
            item for item in models if item != model
        ]:
            self.ai_model_combo.addItem(candidate)
        if not self.ai_model_combo.count() and previous_model:
            self.ai_model_combo.addItem(previous_model)
        self.ai_model_combo.blockSignals(False)
        self._refresh_ai_capability_label()

    def _refresh_ai_capability_label(self, *_args):
        from .glossary_skill import detect_search_capability

        capability = detect_search_capability(self._ai_update_settings())
        self._ai_capability = capability
        # 2026-11-13 (user): say in plain words what the chosen AI can do, and
        # mark the entries that need it, instead of one "无服务端搜索" line.
        if capability["provider_search"]:
            bind_text(self.ai_capability_label, '● 支持联网检索')
            self.ai_capability_label.setToolTip(capability["reason"])
        elif capability.get("tool_search"):
            # 2026-11-16: DeepSeek search now feeds 补上最近版本的新词 and 从零整理 too, not only foreign names.
            bind_text(self.ai_capability_label, '● 支持联网：用 DeepSeek 搜索查资料')
            self.ai_capability_label.setToolTip(capability["reason"])
        else:
            bind_text(self.ai_capability_label, '○ 不能上网：查新词和外语名要换一个 AI')
            bind_text(self.ai_capability_label, '{value0}；AI 完整建库仍可抓取资料并调用模型整理文本。', property='toolTip', value0=capability['reason'])
        web = bool(capability["provider_search"] or capability.get("tool_search"))
        self.ai_bar.setProperty("web", "yes" if web else "no")
        self.ai_bar.style().unpolish(self.ai_bar)
        self.ai_bar.style().polish(self.ai_bar)
        if capability["provider_search"] or capability.get("tool_search"):
            self.ai_update_button.set_badge("")
        else:
            bind_text(self.ai_update_button, '🔒 需换 AI',
                      property='badge')
            self.ai_update_button.set_badge(self.ai_update_button.badge.text(), "warn")
        self.name_completion_button.set_badge("" if web else str(tr('只会猜')))

    def _ai_update_needs_key(self, settings) -> bool:
        """The chosen AI service has no key: explain before a task is queued (2026-10-15)."""
        from ..app.api_key_explainer import ask_for_key_if_missing

        def status():
            bind_text(self.ai_update_status, 'AI 建库没有运行：还没填 API Key')
            self.ai_update_status.show()
        return ask_for_key_if_missing(self, settings, "polish", status=status)

    def _may_pick_with_ai(self) -> bool:
        """The green box asks before its AI reads a guide."""
        return not self._ai_update_needs_key(self.legacy.RUNTIME_SETTINGS)

    def _ai_update_settings(self) -> dict:
        from .glossary_skill import settings_with_service_override

        service_id = str(self.ai_service_combo.currentData() or "")
        model = str(self.ai_model_combo.currentText() or "").strip()
        settings = dict(self.legacy.RUNTIME_SETTINGS)
        if not service_id:
            from ..providers.llm_config import active_service_values
            service_id = str(active_service_values(settings, stage="polish").get("service") or "")
        if service_id:
            settings = settings_with_service_override(settings, service_id, model)
        return settings

    # ------------------------------------------------------------ 任务管理（VII 轮：全局任务状态）

    def _ensure_task_manager(self):
        """惰性创建应用级任务管理器 + 常驻任务栏（切换词库后状态仍可见）。"""
        if self._task_manager is None:
            from .glossary_task_manager import GlossaryUpdateManager

            self._task_manager = GlossaryUpdateManager.instance(self.legacy)
        if not self._task_manager_wired:
            manager = self._task_manager
            manager.task_added.connect(lambda _tid: self._on_task_structure_changed())
            manager.task_removed.connect(lambda _tid: self._on_task_structure_changed())
            manager.task_progress.connect(lambda _tid: self._on_task_progress())
            manager.task_finished.connect(self._on_task_finished)
            manager.task_failed.connect(self._on_task_failed)
            self._task_manager_wired = True
        if self.ai_task_strip is None:
            from .glossary_skill_ui import GlossaryTaskStrip

            self.ai_task_strip = GlossaryTaskStrip(self._task_manager, self)
            self.ai_task_strip.request_review.connect(self._on_task_review)
            self.ai_task_strip.request_cancel.connect(self._on_task_cancel)
            self.ai_task_strip.request_resume.connect(self._on_task_resume)
            self.ai_task_strip.request_remove.connect(
                lambda tid: self._task_manager.remove(tid)
            )
            host = self.ai_update_status.parent()
            if host is not None:
                host.layout().insertWidget(host.layout().indexOf(self.ai_update_status), self.ai_task_strip)
        return self._task_manager

    def _on_task_structure_changed(self):
        strip = getattr(self, "ai_task_strip", None)
        if strip is not None:
            strip.refresh()
        self._refresh_ai_update_buttons()

    def _on_task_progress(self):
        strip = getattr(self, "ai_task_strip", None)
        if strip is not None:
            strip.refresh()

    def _on_task_cancel(self, task_id: str):
        manager = self._ensure_task_manager()
        manager.cancel(task_id)

    def _on_task_resume(self, task_id: str):
        from .glossary_skill import detect_search_capability

        manager = self._ensure_task_manager()
        task = manager.get(task_id)
        if task is None:
            return
        settings = self._ai_update_settings()
        if self._ai_update_needs_key(settings):
            return
        new_id, created = manager.submit(
            task.game,
            "full",
            settings,
            service_label=str(detect_search_capability(settings).get("service") or ""),
            model_label=str(detect_search_capability(settings).get("model") or ""),
            resume_task_id=task_id,
            library_id=task.library_id,
        )
        if created:
            self._show_toast(tr('已从检查点继续「{value0}」完整建库。', value0=task.game))
        else:
            self._show_toast(tr('「{value0}」已有同模式任务在队列/运行中。', value0=task.game))

    def _on_task_review(self, task_id: str):
        manager = self._ensure_task_manager()
        task = manager.get(task_id)
        if task is None:
            return
        if task.status in {"finished", "partial"} and task.result:
            self._open_update_review(task.game, task.result)
        elif task.status in {"running", "queued", "cancelled", "failed"}:
            self._open_task_candidates(task)

    def _open_task_candidates(self, task):
        from .glossary_skill_ui import GlossaryTaskCandidatesDialog

        mw = self.owner
        content = GlossaryTaskCandidatesDialog(
            self.owner, task, mw._modal_host.body if hasattr(mw, "_modal_host") else self
        )
        if hasattr(mw, "_modal_host"):
            mw._modal_host.show_content(
                content,
                title=f"实时候选｜{task.game}",
                size=(900, 620),
                min_size=(640, 420),
            )

    def _on_task_finished(self, task_id: str, game: str, result):
        self._on_task_structure_changed()
        outcome=(result or {}).get('outcome') or {}
        if outcome.get('status') in {'blocked','failed','no_verified_content'}:
            self.ai_update_status.setText(f'「{game}」'+outcome['message'])
            if game==self.state.get('game'):self._open_update_review(game,result)
            self._show_toast(f'「{game}」'+outcome['message'])
            return
        if outcome.get('status') == 'no_changes':
            if game == self.state.get('game'):
                self._open_update_review(game, result)
            self._show_toast(f'「{game}」成功无新增：' + outcome.get('message', '本次核对范围内无变化'))
            return
        diffs = (result or {}).get("diffs", ()) or ()
        new = sum(1 for d in diffs if getattr(d, "change_type", "") == "new")
        alias = sum(1 for d in diffs if getattr(d, "change_type", "") == "alias_supplement")
        mode_label = "完整建库" if (result or {}).get("mode") == "full" else "更新"
        if (result or {}).get('partial'):
            mode_label += '部分'
        if game == self.state.get("game"):
            self._open_update_review(game, result)
            self._show_toast(tr('「{value0}」{value1}完成：新增候选 {value2} · 别名补充 {value3}。', value0=game, value1=tr(mode_label), value2=new, value3=alias))
        else:
            # 归属正确：无论当前页选中哪个游戏，完成提示都指向任务自己的游戏。
            self._show_toast(
                tr('「{value0}」{value1}完成：新增候选 {value2} · 别名补充 {value3}（在任务栏点「查看」审阅）。', value0=game, value1=tr(mode_label), value2=new, value3=alias)
            )

    def _on_task_failed(self, task_id: str, game: str, code: str, message: str):
        self._on_task_structure_changed()
        if code == "cancelled":
            self._show_toast(tr('「{value0}」更新已取消（已完成批次保留在检查点）。', value0=game))
            return
        bind_text(self.ai_update_status, '「{game}」更新失败（{code}）：{message}', game=game, code=code, message=message)
        self.ai_update_status.show()
        self._show_toast(tr('「{value0}」更新失败：{value1}', value0=game, value1=message[:80]))

    def _refresh_ai_update_buttons(self):
        """按钮语义由全局任务状态推导，不再被 refresh_current_game 重置。"""
        manager = self._task_manager
        if manager is None:
            has_game = bool(self.state.get("game"))
            self.ai_update_button.setEnabled(has_game)
            self.ai_full_button.setEnabled(has_game)
            self.ai_batch_button.setEnabled(has_game)
            return
        game = self.state.get("game")
        pending = manager.pending_for_game(game) if game else None
        self.ai_update_button.setEnabled(bool(game))
        self.ai_full_button.setEnabled(bool(game))
        if pending is not None:
            label = "更新中（查看任务）" if pending.status == "running" else "已排队（查看任务）"
            # 只改同模式按钮；另一模式仍可发起（提交后进队列）
            if pending.mode == "full":
                self.ai_full_button.setText(label)
                bind_text(self.ai_update_button, '补上最近版本的新词')
            else:
                self.ai_update_button.setText(label)
                bind_text(self.ai_full_button, '从零整理一整个词库')
        else:
            bind_text(self.ai_update_button, '补上最近版本的新词')
            bind_text(self.ai_full_button, '从零整理一整个词库')

    def _start_ai_update(self, mode: str = "incremental", *, execution_mode='full'):
        from .glossary_skill import detect_search_capability

        game_name = self.state.get("game", "")
        if not game_name:
            self._show_toast("请先选择要更新的游戏词库。")
            return
        settings = self._ai_update_settings()
        if self._ai_update_needs_key(settings):
            return
        manager = self._ensure_task_manager()
        import copy
        settings = copy.deepcopy(settings)
        if mode == 'full':
            settings.setdefault('models', {})['glossary_execution_mode'] = 'full'
        capability = detect_search_capability(settings)
        if mode != 'full' and not capability["provider_search"] and not capability.get("tool_search"):
            self._show_toast(
                "「补上最近版本的新词」要用能联网的 AI：在「让 AI 上网找」底下换成 DeepSeek、百炼、Grok 或 Antigravity；"
                "也可以用「从一段文字里挑词」。"
            )
            return
        service_label = self.ai_service_combo.currentText() or str(capability.get("service") or "")
        task_id, created = manager.submit(
            game_name,
            mode,
            settings,
            service_label=service_label,
            model_label=str(capability.get("model") or ""),
            library_id=self._library_key(game_name),
        )
        if not created:
            # 同游戏+同模式去重：点击直接带用户去看任务，而不是抛一句"已有任务"。
            task = manager.get(task_id)
            if task is not None and task.status in {"finished", "partial"} and task.result:
                self._open_update_review(task.game, task.result)
            elif task is not None:
                self._open_task_candidates(task)
            return
        mode_label = "从零整理一整个词库" if mode == "full" else "补上最近版本的新词"
        message = tr('「{value0}」{value1}已提交。切到其它词库也能在任务栏看到进度。', value0=game_name, value1=tr(mode_label))
        if capability.get("tool_search") and not capability["provider_search"]:
            from .deepseek_term_sources import cost_usd, planned_requests
            planned = planned_requests(str(getattr(self.legacy, "learned_content_type", lambda _n: "game")(game_name)))
            message += tr('DeepSeek 搜索最多约 {value0} 次（约 {value1} 美元），另加一次模型整理。',
                          value0=planned, value1=f'{max(0.01, cost_usd(planned, 0)):.2f}')
        self._show_toast(message)
        self._on_task_structure_changed()

    def _open_update_review(self, game_name: str, result):
        from .glossary_skill_ui import GlossaryUpdateReviewDialog

        mw = self.owner
        content = GlossaryUpdateReviewDialog(
            self.owner, game_name, result, mw._modal_host.body if hasattr(mw, "_modal_host") else self
        )

        def on_applied(_game, session):
            added, duplicates = session.get("added", 0), session.get("duplicates", 0)
            self._notify_library_changed()
            self._mappings_cache.pop(game_name, None)
            self._builtin_entry_cache.pop(game_name, None)
            self.refresh_current_game()
            self._refresh_game_item_counts()
            extra = tr("（{count} 条已存在，未重复入库）", count=duplicates) if duplicates else ""
            failure = tr("；{count} 条保存失败，请在预览中重试", count=session["failed"]) if session.get("failed") else ""
            history = tr("；撤销记录未保存") if session.get("history_saved") is False else ""
            self._show_toast(tr('已应用 {value0} 条更新{value1}{value2}{value3}。', value0=added, value1=extra, value2=failure, value3=history))

        content.application_result.connect(on_applied)
        if hasattr(mw, "_modal_host"):
            mw._modal_host.show_content(
                content,
                title=f"联网更新预览｜{game_name}",
                size=(1180, 760),
                min_size=(900, 600),
            )
        else:
            from twobyteasr.design.main_ui_dialogs import SpringDialog
            host = SpringDialog(self)
            bind_text(host, '联网更新预览｜{game_name}', property='windowTitle', game_name=game_name)
            lay = QVBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(content, 1)
            host.resize(1180, 760)
            host.show()

    def _open_batch_update(self):
        from .glossary_skill_ui import BatchUpdateDialog

        games = []
        for index in range(self.game_list.count()):
            item = self.game_list.item(index)
            name = str(item.data(Qt.ItemDataRole.UserRole) or "")
            if name and name != self.state.get("game"):
                games.append(name)
        games.sort()
        mw = self.owner
        content = BatchUpdateDialog(
            self.owner, games, self._ai_update_settings,
            mw._modal_host.body if hasattr(mw, "_modal_host") else self,
        )

        def on_batch_finished(_summary):
            self._mappings_cache.clear()
            self._builtin_entry_cache.clear()
            self._builtin_cache.clear()
            self.refresh_current_game()
            self._refresh_game_item_counts()

        content.batch_finished.connect(on_batch_finished)
        if hasattr(mw, "_modal_host"):
            mw._modal_host.show_content(
                content,
                title="批量更新游戏词库",
                size=(640, 560),
                min_size=(520, 440),
            )
        else:
            from twobyteasr.design.main_ui_dialogs import SpringDialog
            host = SpringDialog(self)
            bind_text(host, '批量更新游戏词库', property='windowTitle')
            lay = QVBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(content, 1)
            host.resize(640, 560)
            host.show()

    def _open_update_history(self):
        from .glossary_skill_ui import GlossaryUpdateHistoryDialog

        game_name = self.state.get("game", "")
        if not game_name:
            self._show_toast("请先选择游戏。")
            return
        mw = self.owner
        content = GlossaryUpdateHistoryDialog(
            self.owner, game_name, mw._modal_host.body if hasattr(mw, "_modal_host") else self
        )
        if hasattr(mw, "_modal_host"):
            def _after():
                self.refresh_current_game()
            mw._modal_host.show_content(
                content, title=f"更新记录｜{game_name}", size=(640, 520), on_closed=_after,
            )
        else:
            content.show()
