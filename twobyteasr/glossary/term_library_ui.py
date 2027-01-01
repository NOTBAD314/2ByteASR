"""Term library page of the main window and the glossary picker.

``TermLibraryPage`` hosts ``main_ui_glossary.TermLibraryDialog`` as a main-window
page; ``GlossaryPickerDialog`` chooses which glossaries a run uses.
Split out of ``app/ui.py`` on 2026-10-15; ``ui`` still exports these names.
"""
from __future__ import annotations

import os
import sys
import threading
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout,
    QWidget,
)

from ..app.main_ui_helpers import _active_theme_definition
from ..design.ui_navigation import NAVIGATION_QSS
from ..design.ui_theme import GREEN, MUTED
from ..design.ui_widgets import AnimatedButton
from ..i18n import apply_ui_language, bind_text, current_language, tr
from ..i18n_widgets import bind_item
from ..design.typography import emphasized

if TYPE_CHECKING:
    from ..app.ui import MainWindow


class GlossaryPickerDialog(QWidget):
    """本批词库多选器（hosted inside ModalHost）。

    No top-level native window. Host provides title/X/backdrop/Esc.
    Content shows at final size immediately; only backdrop fades.
    """

    _counts_ready = Signal(object)

    def __init__(self, owner: "MainWindow", container: QWidget | None = None):
        parent = container if container is not None else owner
        super().__init__(parent)
        self.owner = owner
        self.legacy = owner.legacy
        self._selected: set[str] = set(owner._enabled_glossary_ids())
        self._feedback = {}
        self._counts_ready.connect(self._show_counts)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(8)
        hint = bind_text(QLabel(), '选择本批要使用的词库。')
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.search = QLineEdit()
        bind_text(self.search, '搜索词库…', property='placeholderText')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        layout.addWidget(self.search)
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("glossaryPickerList")
        self.list_widget.setProperty("i18nItems", True)
        self.list_widget.itemChanged.connect(self._selection_changed)
        layout.addWidget(self.list_widget, 1)
        self.selection_note = QLabel()
        self.selection_note.setObjectName("statusWarn")
        self.selection_note.setWordWrap(True)
        self.selection_note.hide()
        layout.addWidget(self.selection_note)
        self.select_all = AnimatedButton("全选")
        self.select_all.setObjectName("flat")
        self.select_all.clicked.connect(self._toggle_select_all)
        layout.addWidget(self.select_all, 0, Qt.AlignmentFlag.AlignRight)
        actions = QHBoxLayout()
        actions.addStretch(1)
        save_button = AnimatedButton("确定")
        save_button.setObjectName("primary")
        save_button.clicked.connect(self._accept_choice)
        actions.addWidget(save_button)
        close_button = AnimatedButton("取消")
        close_button.setObjectName("outline")
        close_button.clicked.connect(self._cancel_choice)
        actions.addWidget(close_button)
        layout.addLayout(actions)
        self._result = None
        self._populate()

    def _accept_choice(self):
        self._result = self.selected_ids()
        # Notify host to close (if hosted) or do nothing if used directly.
        mw = self._find_main_window()
        if mw and hasattr(mw, "_modal_host") and mw._modal_host.isVisible():
            mw._modal_host._request_close()
        else:
            # Fallback if somehow not hosted: try to close parent dialog if any.
            p = self.parentWidget()
            while p and not isinstance(p, QDialog):
                p = p.parentWidget()
            if p:
                p.accept()
            else:
                self.hide()

    def _cancel_choice(self):
        self._result = None
        mw = self._find_main_window()
        if mw and hasattr(mw, "_modal_host") and mw._modal_host.isVisible():
            mw._modal_host._request_close()
        else:
            p = self.parentWidget()
            while p and not isinstance(p, QDialog):
                p = p.parentWidget()
            if p:
                p.reject()
            else:
                self.hide()

    def _find_main_window(self):
        p = self.parentWidget()
        while p:
            if hasattr(p, "_modal_host"):
                return p
            p = p.parentWidget()
        return None

    def selected_ids(self) -> list[str]:
        result = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.checkState() == Qt.CheckState.Checked:
                result.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return list(dict.fromkeys(result))

    def take_result(self):
        r = self._result
        self._result = None
        return r

    def _available_entries(self) -> list[tuple[str, str]]:
        """(display_name, identity) 可用词库：profiles + learned + history。"""
        catalog = getattr(self.legacy, "glossary_catalog", None)
        if callable(catalog):
            return [(str(row["name"]), str(row["id"])) for row in catalog()]
        entries: dict[str, str] = {}
        profiles = getattr(self.legacy, "load_game_profiles", lambda: {})() or {}
        for name in profiles:
            entries[self.legacy.runtime_game_identity(name)] = str(name)
        learned = getattr(self.legacy, "load_learned_term_payload", lambda: {"games": {}})()
        for _key, entry in (learned or {}).get("games", {}).items():
            if isinstance(entry, dict):
                name = str(entry.get("game", ""))
                if name:
                    entries.setdefault(self.legacy.runtime_game_identity(name), name)
        return [(name, identity) for identity, name in entries.items()]

    def _populate(self):
        self.list_widget.clear()
        entries = {identity: name for name, identity in self._available_entries()}
        for identity in sorted(self._selected - entries.keys()):
            entries[identity] = identity
        for identity, name in entries.items():
            item = bind_item(QListWidgetItem(), '{name} · 正在统计词数…', name=name)
            item.setData(Qt.ItemDataRole.UserRole, identity)
            item.setData(Qt.ItemDataRole.UserRole + 1, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if identity in self._selected else Qt.CheckState.Unchecked
            )
            self.list_widget.addItem(item)
        # Counting large built-ins builds their matching rules. Keep selection
        # and search responsive while the immutable snapshots are counted.
        legacy, deliver = self.legacy, self._counts_ready
        cancelled = threading.Event()
        self.destroyed.connect(lambda *_: cancelled.set())

        def count_terms():
            from .selection_feedback import SelectionFeedback, excluded_entries
            from .terminology import GlossarySnapshot, snapshot_glossaries
            try:
                libraries = snapshot_glossaries(legacy, entries).libraries
                excluded = excluded_entries(legacy, [lib.id for lib in libraries if not (lib.terms or lib.reference_terms)])
                result = {}
                for lib in libraries:
                    if cancelled.is_set():
                        return
                    result[lib.id] = SelectionFeedback.from_summary(GlossarySnapshot((lib,)).summary(), excluded=excluded)
            except (OSError, ValueError):
                result = {}
            try:
                deliver.emit(result)
            except RuntimeError:  # picker was closed while counting
                pass

        threading.Thread(target=count_terms, name='glossary-picker-counts', daemon=True).start()

    def _show_counts(self, feedback):
        self._feedback = feedback
        self.list_widget.blockSignals(True)
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            info = feedback.get(item.data(Qt.ItemDataRole.UserRole))
            label = info.picker_label() if info else tr('词数暂时无法读取')
            bind_item(item, '{name} · {count_label}', name=item.data(Qt.ItemDataRole.UserRole + 1), count_label=label)
            item.setToolTip(item.text())
            if info and info.warns:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
        self.list_widget.blockSignals(False)
        self._apply_filter(self.search.text())
        self._selection_changed()

    def _selection_changed(self, *_args):
        selected = [self._feedback.get(identity) for identity in self.selected_ids()]
        empty = any(info and info.empty for info in selected)
        if empty:
            bind_text(self.selection_note, '空词库不会参与匹配。请到「管理术语库」添加词条。')
        self.selection_note.setVisible(empty)

    def _apply_filter(self, text=""):
        query = text.strip().casefold()
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            item.setHidden(bool(query) and query not in item.text().casefold())

    def _toggle_select_all(self):
        all_checked = all(
            self.list_widget.item(i).checkState() == Qt.CheckState.Checked
            for i in range(self.list_widget.count())
        )
        state = Qt.CheckState.Unchecked if all_checked else Qt.CheckState.Checked
        self.list_widget.blockSignals(True)
        for i in range(self.list_widget.count()):
            self.list_widget.item(i).setCheckState(state)
        self.list_widget.blockSignals(False)
        self._selection_changed()


TERM_LIBRARY_PAGE_QSS = NAVIGATION_QSS + f"""
QWidget#termLibraryPage {{
    background: transparent;
}}
QFrame#termWorkspaceSidebar {{
    background: #f4f1ea;
    border: 1px solid #ded7ca;
    border-radius: 12px;
}}
QLabel#termWorkspaceLabel {{
    color: {MUTED};
    font-weight: 600;
}}
QLabel#termSyncStatus {{
    color: {GREEN};
    font-size: 12px;
}}
"""


@emphasized
def build_term_library_page_qss(theme=None) -> str:
    from twobyteasr.design.qss_retheme import retheme_qss

    from twobyteasr.design.semantic_qss import build_semantic_qss
    active = theme or _active_theme_definition()
    return retheme_qss(TERM_LIBRARY_PAGE_QSS, active) + build_semantic_qss(active)


# Imported by the library's construction; Home's idle preparation loads them
# first, one per turn (from the first visit's module list, 2026-11-18).
_LIBRARY_MODULES = (
    'twobyteasr.glossary.glossary_page_parts', 'twobyteasr.glossary.learning_review_ui',
    'twobyteasr.glossary.multilingual_terms', 'twobyteasr.glossary.multilingual_terms_ui',
    'twobyteasr.glossary.terminology', 'twobyteasr.glossary.glossary_lint',
    'twobyteasr.glossary.smart_glossary', 'twobyteasr.glossary.summary_process',
    'twobyteasr.glossary.glossary_task_manager', 'twobyteasr.glossary.glossary_skill',
    'twobyteasr.glossary.glossary_skill_ui', 'twobyteasr.glossary.glossary_hub',
    'twobyteasr.glossary.glossary_hub_ui', 'twobyteasr.subtitle_rules.chinese_punctuation',
)
_VISIT_SLICE_MS = 25   # construction work per event-loop turn on a first visit


class TermLibraryPage(QWidget):
    """The resident page round the library: a placeholder until it is built, then the library alone
    (2026-12-21, draft 甲: its own two cards fill the page; 「返回字幕识别」 is in the header)."""

    def __init__(self, owner: "MainWindow", parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.setObjectName("termLibraryPage")
        self.setStyleSheet(build_term_library_page_qss())

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._content_layout = outer
        self.library = None
        self._placeholder = QFrame()
        self._placeholder.setObjectName("termLibraryContent")
        placeholder_layout = QVBoxLayout(self._placeholder)
        placeholder_layout.setContentsMargins(24, 24, 24, 24)
        placeholder_layout.addStretch(1)
        loading = QLabel("正在载入术语库…")
        loading.setObjectName("muted")
        loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(loading)
        placeholder_layout.addStretch(1)
        outer.addWidget(self._placeholder, 1)

    def refresh_theme_palette(self) -> None:
        self.setStyleSheet(build_term_library_page_qss())

    def _pending(self):
        """The library widget under construction (2026-11-18); ``library`` stays
        None until it is complete, so callers never see a half-built page."""
        pending = self.__dict__.get('_pending_library')
        if pending is None:
            from .main_ui_glossary import TermLibraryDialog
            pending = self._pending_library = TermLibraryDialog(self.owner, self, page_mode=True, deferred=True)
            pending.hide()
        return pending

    def _attach_library(self):
        library, self._pending_library = self.__dict__.get('_pending_library'), None
        if library is None:
            return self.library
        library.finish_construction()
        self.library = library
        self.owner._term_library_dialog = self.library
        self._content_layout.replaceWidget(self._placeholder, self.library)
        self._placeholder.hide()
        self.library.show()
        language = getattr(self.owner, "_ui_language", current_language())
        apply_ui_language(self, language)
        self.setProperty("_2b_language_applied", language)
        return self.library

    def _ensure_library(self):
        if self.library is not None:
            return self.library
        self._pending()
        return self._attach_library()

    def prepare_hidden_steps(self):
        """Build the library while the page is hidden (Home's idle preparation).

        2026-11-18: the first visit imported the glossary modules and built the
        library (300-500 ms) after the page switch. Each ``yield`` gives the
        event loop a turn; a visit in the middle finishes the rest itself.
        """
        from shiboken6 import isValid
        from ..app.studio_module_preload import import_module
        from ..design.gui_slices import GuiSlice

        def interrupted():
            return not isValid(self) or self.isVisible() or self.library is not None

        def interrupted_by_visit():
            return not isValid(self) or self.isVisible()

        if interrupted():
            return
        for name in _LIBRARY_MODULES:
            import_module(name)
            yield
            if interrupted():
                return
        library = self._pending()
        yield
        for _ in library.construction_steps():
            yield
            if interrupted():
                return
        if interrupted():   # finished by a visit while this waited
            return
        self._attach_library()
        yield
        if not isValid(self) or self.isVisible():
            return
        target = library._canonical(library.game_box_text())
        if not target and library.game_list.count():
            target = str(library.game_list.item(0).data(Qt.ItemDataRole.UserRole) or '')
        library.prepare_game_data(target)
        yield
        # 2026-11-19 (user: going to the term library stalls, then there is no motion to feel): the
        # first game is selected and its rows are made here too; the first visit made them behind
        # the old page's picture (0.2-0.25 s) before anything moved.
        if os.environ.get('TWOBYTEASR_TERMS_PRESELECT', '1') != '0' and library.game_list.currentItem() is None:
            self._select_initial()
            yield
        for waiting in self._first_view_steps(library):
            if interrupted_by_visit():
                return
            yield waiting
        if interrupted_by_visit():
            return
        budget = GuiSlice(12)
        for widget in reversed(self.findChildren(QWidget)):
            if not isValid(self) or self.isVisible():
                return
            if isValid(widget):
                widget.ensurePolished()
            if budget.due():
                yield
                budget.resume()

    def _visit_steps(self):
        from ..app.studio_module_preload import import_module
        for name in _LIBRARY_MODULES:
            if name not in sys.modules:
                import_module(name)
                yield
        library = self._pending()
        yield
        yield from library.construction_steps()
        # 2026-12-21 (user: the page is not the same when entered and when loaded): the library
        # takes the placeholder's place once, with its cards and counts, not part by part.
        if library.game_list.currentItem() is None:
            self._select_initial(library)
            yield True
        yield from self._first_view_steps(library)

    def _first_view_steps(self, library):
        """The selected library's cards, every sidebar count and the line about this batch; True
        while a worker has them."""
        from shiboken6 import isValid
        yield from library.sidebar_count_steps()
        deadline = time.monotonic() + 2.0
        while (isValid(library) and time.monotonic() < deadline
               and not (library.first_view_ready() and library.__dict__.get('_batch_shown') is not None)):
            library._start_batch_summary()       # without the wait for a quiet moment of a seen page
            yield True

    def settle_first_frame(self):
        """Called by the main window before this page's picture is taken (``_switch_page``)."""
        if self.library is not None:
            self.library.settle_first_frame()

    def settle_hidden_page(self):
        """The same on the hidden, prepared page (``idle_prepare.prerender_hidden_page``). Hidden
        widgets are laid out only by a grab."""
        if self.library is None:
            return
        # The texts of the selected library came after the language pass of ``_attach_library``.
        apply_ui_language(self, getattr(self.owner, "_ui_language", current_language()))
        for _ in range(3):
            self.grab(QRect(0, 0, 1, 1))
            self.library.settle_first_frame()

    def _build_after_first_frame(self):
        """A visit before the idle preparation finished: build in turns."""
        if self.__dict__.get('_building_queued', False):
            return
        self._building_queued = True
        from ..design.gui_slices import GuiSlice
        steps = self._visit_steps()
        budget = GuiSlice(_VISIT_SLICE_MS)

        def run():
            if self.library is not None:   # completed by _ensure_library() meanwhile
                self._building_queued = False
                if self.isVisible():
                    self._select_initial()
                return
            budget.resume()
            for waiting in steps:
                if waiting or budget.due():
                    QTimer.singleShot(8 if waiting else 0, self, run)
                    return
            self._building_queued = False
            self._show_built_library()

        run()

    def _show_built_library(self):
        """Replace the placeholder, if the page is already seen with one fade (``PageHold`` has its own)."""
        from ..design.transitions import capture_page, is_held, start_page_crossfade
        picture = capture_page(self) if self.isVisible() and not is_held(self) else None
        self._attach_library()
        self.library.settle_first_frame()
        start_page_crossfade(self, picture)

    def page_settled(self) -> bool:
        """The library is built and in place with its cards and counts (the main window shows a
        page only then: ``design.transitions.PageHold``), not the 「正在载入术语库…」 placeholder."""
        return (self.library is not None and not self.__dict__.get('_building_queued', False)
                and self.library.first_view_ready())

    def prepare_for_show(self):
        if self.library is None:
            # The placeholder (正在载入术语库…) stays up while the rest is built.
            self._build_after_first_frame()
            return
        self._select_initial()

    def _select_initial(self, library=None):
        library = library or self._ensure_library()     # given: still out of sight (_visit_steps)
        current = library.game_list.currentItem()
        target = library._canonical(library.game_box_text())
        if target and (current is None or library._game_identity(
                current.data(Qt.ItemDataRole.UserRole)) != library._game_identity(target)):
            target_identity = library._game_identity(target)
            matching = None
            for index in range(library.game_list.count()):
                item = library.game_list.item(index)
                if library._game_identity(
                    item.data(Qt.ItemDataRole.UserRole)
                ) == target_identity:
                    matching = item
                    break
            if matching is None:
                matching = library.add_game_item(target)
            if current is None and matching is not None:
                library.game_list.setCurrentItem(matching)
                return
        if current is None and library.game_list.count():
            library.game_list.setCurrentRow(0)
            return
        QTimer.singleShot(0, library, library.refresh_on_entry)
