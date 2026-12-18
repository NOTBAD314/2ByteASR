"""Project Hub presentation and preferences behavior for Subtitle Studio."""

from __future__ import annotations

import json
import os
import re
import threading

from ..projects.studio_project import _LIBRARY_INDEX_LOCK
from ..i18n import tr, user_text, current_language, join_text
from ..projects.project_display_name import display_project_name

from time import perf_counter
from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import QObject, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QLineEdit,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QFrame,
    QSizePolicy,
)

from .studio_helpers import _library_duration
from ..projects.studio_project import (
    _LIBRARY_INDEX_SUMMARY_KEYS,
    library_index_entry_stale,
    library_project_snapshot,
    load_library_index,
    load_project,
    project_library_root,
    repair_project_library_metadata,
    save_library_index,
    save_project,
    studio_settings_path,
)
from ..design.studio_theme import (
    StudioComboBox,
    apply_secondary_surface_theme,
    create_studio_menu,
    studio_message_box,
)
from ..design.theme_manager import apply_theme, available_themes, theme_key
from ..design.themed_icons import install_themed_icon
from ..design.ui_theme import theme_definition, theme_display_label

from ..i18n import bind_text

# Card sizing for the recent-projects grid: the column count is derived from
# the live viewport instead of hard breakpoints, so a 16:9 window gains its
# 4th column as soon as real space exists for it.
_GRID_GAP = 24
_GRID_TARGET_CARD_WIDTH = 320
_GRID_MIN_CARD_WIDTH = 280
_GRID_MAX_CARD_WIDTH = 380


# Decoded library covers are cached by bytes, not count: a card view and a
# list view of ~120 projects need two sizes each, which thrashed a 128-entry
# cache on every view switch (2026-10-12).
from ..projects.project_paths import _INTERNAL_PROJECT_DIRS, _internal_project_snapshot

_COVER_CACHE_BYTES = 64 * 1024 * 1024
_COVER_CACHE_ENTRIES = 600
_HERO_COVER_MAX_WIDTH = 1280
def _dedupe_library_records(merged: list[dict[str, object]]) -> list[dict[str, object]]:
    """Formal project entries win. A project id is canonical; legacy projects
    without a stable id fall back to their normalized source-media path."""
    deduplicated: list[dict[str, object]] = []
    logical_seen: set[str] = set()
    for record in merged:
        project_id = str(record.get("project_id", "")).strip().lower()
        media = str(record.get("source_media", "")).strip()
        media_key = str(Path(media).expanduser()).replace("/", "\\").lower() if media else ""
        key = f"project:{project_id}" if project_id else (f"media:{media_key}" if media_key else f"path:{str(record.get('path', '')).lower()}")
        if key in logical_seen:
            continue
        logical_seen.add(key)
        deduplicated.append(record)
    return deduplicated


def _library_display_signature(records: list[dict[str, object]]) -> tuple:
    """What the cards, rows and hero show of each record, in order.

    Bookkeeping fields (underscore keys: summary/repair flags, presence) and
    the informational ``status`` string are excluded, so the background scan
    of an unchanged library compares equal to the first paint from the index
    and does not rebuild every card a second time.

    2026-11-27 (user: the project library keeps flickering): the cover file's stamp
    (``cover_mtime_ns``/``cover_size``) is not shown either. The scan adds it to records the
    index lacked, which made every card look new: all of them were destroyed and rebuilt, once
    per partial scan result. A changed cover is reloaded in place (``_refresh_card_covers``).
    """
    return tuple(
        tuple(sorted((str(key), repr(value)) for key, value in record.items()
                     if not str(key).startswith("_") and key not in _SIGNATURE_IGNORED))
        for record in records
    )


_SIGNATURE_IGNORED = frozenset({"status", "summary_version", "last_opened", "modified",
                                "cover_mtime_ns", "cover_size"})


class _ProjectCard(QToolButton):
    """Composite card that keeps the legacy QToolButton click contract."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._project_text = ""
        self.setText("")

    def set_project_text(self, value: str) -> None:
        self._project_text = str(value)

    def text(self) -> str:
        return self._project_text


class _NameRelay(QObject):
    """Carries names read on the library-names thread to the GUI thread."""
    ready = Signal(str, str)


class StudioHubMixin:
    def _initialize_library_state(self):
        self._hub_ui_ready = False
        self._hub_rebuilding = False
        self._hub_layout_refreshing = False
        self._hub_render_signature = None
        self._hub_library_records = None
        self._hub_display_records = []
        self._hub_card_widgets = []
        self._hub_row_widgets = []
        self._hub_status_widgets = {}
        self._hub_built_views = set()
        self._library_cover_labels = {}
        self._library_build_generation = 0
        self._hub_scan_generation = 0
        self._hub_scan_pending = False
        self._hub_scan_active_generation = None
        self._library_load_state = 'loading'
        self._library_error = ''
        self._library_presence_generation = 0
        self._library_presence_cancel = threading.Event()
        self._library_presence_thread = None

    def _retire_library_work(self):
        self._hub_ui_ready = False
        self._hub_scan_generation += 1
        self._hub_scan_pending = False
        self._library_build_generation += 1
        self._library_presence_generation += 1
        self._library_presence_cancel.set()
        for timer in getattr(self, '_library_build_timers', {}).values():
            timer.stop()
        for name in ('_hub_scan_timer', '_hub_relayout_timer', '_library_presence_timer'):
            timer = getattr(self, name, None)
            if timer is not None:timer.stop()
        self._library_cover_labels.clear()
        queue = getattr(self, '_library_cover_queue', None)
        if queue is not None:queue.put(None)

    def _library_trace(self, event, **fields):
        from ..diagnostics.event_log import emit
        emit('studio.library', component='studio_hub', result=event,
             generation=self._hub_scan_generation, **fields)

    _LIBRARY_BUILD_BATCH = 8
    # Cards / rows built when the library opens; more are built as the user
    # scrolls towards the end (2026-10-12: building all ~120 cards kept the
    # page janky for seconds after it appeared).
    _LIBRARY_INITIAL_CARD_ROWS = 4
    _LIBRARY_INITIAL_LIST_ROWS = 24
    # 2026-10-22 (user, 132 projects, crashes entering Studio): build only the
    # first 10 projects; 10 more each time the user scrolls near the end.
    # Card rows are always completed.
    _LIBRARY_PAGE = 10

    def _apply_hub_paper_texture(self, widget: QWidget) -> None:
        """Create one deterministic warm paper tile; never repaint it per frame."""
        tile = QPixmap(96, 96)
        tile.fill(QColor("#F7F2E8"))
        painter = QPainter(tile)
        for index in range(92):
            x = (index * 37 + 11) % 96
            y = (index * 53 + 7) % 96
            alpha = 3 + (index % 3) * 2
            painter.setPen(QColor(112, 91, 62, alpha))
            painter.drawPoint(x, y)
        painter.setPen(QColor(255, 255, 255, 6))
        for y in range(8, 96, 18):
            painter.drawLine(0, y, 95, y + 2)
        painter.end()
        palette = widget.palette()
        palette.setBrush(QPalette.ColorRole.Window, QBrush(tile))
        palette.setBrush(QPalette.ColorRole.Base, QBrush(tile))
        widget.setPalette(palette)
        widget.setAutoFillBackground(True)

    @staticmethod
    def _library_grid_metrics(viewport_width: int) -> tuple[int, int, int]:
        gap = _GRID_GAP
        # Reserve a scrollbar gutter so a later vertical bar cannot push the
        # grid past the visible viewport (horizontal scrolling is disabled).
        available = max(_GRID_MIN_CARD_WIDTH, int(viewport_width) - 84 - 18)
        columns = max(1, (available + gap) // (_GRID_TARGET_CARD_WIDTH + gap))
        card_width = (available - gap * (columns - 1)) // columns
        card_width = max(_GRID_MIN_CARD_WIDTH, min(_GRID_MAX_CARD_WIDTH, card_width))
        return columns, card_width, gap

    def _library_layout_width(self) -> int:
        """Width the card grid is laid out for.

        The scroll area's own width, not its viewport's: the viewport narrows
        when the vertical bar appears after the first cards, which changed the
        card width by a few pixels and rebuilt every card a second time. The
        grid metrics already keep a scrollbar gutter.
        """
        scroll = getattr(self, "project_library_scroll", None)
        if scroll is None:
            return self.width()
        # Entering Studio shows the page / hub; their layouts may not have
        # caught up with the window yet. Settle only the chain from the window
        # down to the scroll area (never the hidden editor tree) first.
        chain, widget = [], scroll
        while widget is not None:
            chain.append(widget)
            if widget.isWindow():
                break
            widget = widget.parentWidget()
        for widget in reversed(chain):
            layout = widget.layout()
            if layout is not None:
                layout.activate()
        width = max(0, scroll.width() - 2 * scroll.frameWidth())
        if width < 200 and not scroll.isVisible():
            # 2026-11-27 (user: entering the library flashes): the first build ran while the page
            # was still hidden at Qt's default 100 px, so one narrow column was built and replaced
            # by the real grid a moment later. The grid spans the window: take its width.
            width = max(width, chain[-1].width() - 2 * scroll.frameWidth())
        return width

    def _library_visible_content_width(self) -> int:
        scroll = getattr(self, "project_library_scroll", None)
        if scroll is None:
            return max(360, self.width() - 84)
        return max(360, scroll.viewport().width() - 84)

    def _sync_resume_hero_geometry(self) -> None:
        """Size the hero preview to the cover aspect so it neither crops nor letterboxes."""
        if not hasattr(self, "resume_hero") or not hasattr(self, "resume_preview"):
            return
        visible = self._library_visible_content_width()
        if hasattr(self, "project_library_header"):
            self.project_library_header.setMaximumWidth(visible)
        self.resume_hero.setMaximumWidth(visible)
        info_min = 280
        chrome = 22 + 16 + 18
        aspect = float(getattr(self, "_resume_cover_aspect", 16 / 9) or (16 / 9))
        aspect = max(1.2, min(2.0, aspect))
        has_cover = bool(getattr(self, "_resume_has_cover", False))
        self.resume_preview.setVisible(has_cover)
        if not has_cover:
            # Empty artwork carries no information. Let project titles and
            # the recent grid occupy the first screen instead of a giant CC.
            self.resume_hero.setFixedHeight(224)
            return
        preview_h = min(280, max(192, round(visible * 0.20)))
        preview_w = round(preview_h * aspect)
        if preview_w + info_min + chrome > visible:
            preview_w = max(200, visible - info_min - chrome)
            preview_h = max(1, round(preview_w / aspect))
        self.resume_preview.setFixedSize(preview_w, preview_h)
        self.resume_hero.setFixedHeight(preview_h + 32)

    def _refresh_studio_empty_state(self, *, rescan: bool = True) -> None:
        if not self._hub_ui_ready or getattr(self, '_close_requested', False):
            return
        if getattr(self, '_hub_layout_refreshing', False):
            return
        self._hub_layout_refreshing = True
        try:
            # 2026-09-19：会话首次进入工程库时用持久化索引播种 records
            # （零解析、零媒体探测，首屏即全量列表）。仅一次：之后的
            # records=None 表示"显式丢弃扫描结果"（删除流程/测试语义），
            # 回退 recent 直读。
            if (
                getattr(self, "_hub_library_records", None) is None
                and not getattr(self, "_hub_records_seeded", False)
            ):
                self._hub_records_seeded = True
                started = perf_counter()
                self._hub_library_records = self._library_records_from_index()
                self._library_trace('index_seed',count=len(self._hub_library_records or []),
                    duration_ms=round((perf_counter()-started)*1000,3))
            self._rebuild_project_library()
            if rescan:
                self._request_library_scan()
        finally:
            self._hub_layout_refreshing = False

    def _request_library_scan(self) -> None:
        """Read project/recovery metadata off the GUI thread; keep cards usable."""
        if self.project is not None or getattr(self, '_close_requested', False):
            return
        if getattr(self, "_hub_scan_pending", False):
            self._hub_scan_again = True
            return
        now = perf_counter()
        if now - getattr(self, "_hub_scan_started", -10.0) < 1.0:
            timer = getattr(self, "_hub_scan_timer", None)
            if timer is None:
                timer = self._hub_scan_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.timeout.connect(self._request_library_scan)
            if not timer.isActive():
                timer.start(max(1, round((1.0 - now + self._hub_scan_started) * 1000)))
            return
        if not getattr(self, "_hub_scan_connected", False):
            self.library_records_ready_signal.connect(self._library_scan_ready)
            self._hub_scan_connected = True
        self._hub_scan_pending = True
        self._hub_scan_started = now
        # 2026-09-19：扫描代次。删除等改写库结构的操作会 bump 代次；晚到的
        # 过期扫描结果（捕获于删除前）被丢弃并重扫，防止旧列表覆盖新状态。
        self._hub_scan_generation += 1
        scan_generation = self._hub_scan_generation
        self._hub_scan_active_generation = scan_generation
        self._library_load_state = 'loading'
        self._library_error = ''
        self._sync_library_message()
        self._library_trace('scan_started')

        def scan():
            try:
                records = self._project_library_records()
            except Exception as exc:
                import traceback
                self._library_trace('scan_failed', error=str(exc), traceback=traceback.format_exc())
                records = {'error': f'工程库读取失败：{exc}。原工程未被修改。'}
            try:
                self._library_trace('scan_finished', count=len(records) if isinstance(records,list) else None,
                                    duration_ms=round((perf_counter()-now)*1000,3))
                self.library_records_ready_signal.emit(records, scan_generation)
            except RuntimeError:
                pass  # The window may have been closed while files were read.

        threading.Thread(target=scan, name="studio-library-scan", daemon=True).start()

    @staticmethod
    def _check_library_presence(records) -> dict[str, tuple[bool, bool | None]]:
        """(project file present, source media present or None) per record path."""
        presence: dict[str, tuple[bool, bool | None]] = {}
        if not isinstance(records, list):
            return presence
        for record in records:
            if not isinstance(record, dict):
                continue
            path = str(record.get("path", "") or "")
            if not path:
                continue
            media = str(record.get("source_media") or "").strip()
            try:
                project_present = Path(path).is_file()
            except OSError:
                project_present = False
            try:
                media_present = Path(media).is_file() if media else None
            except OSError:
                media_present = False
            presence[path] = (project_present, media_present)
        return presence

    def _hub_on_screen(self) -> bool:
        empty = getattr(self, "studio_empty", None)
        if empty is None:
            return True  # headless hosts (tests) have no hub widgets
        try:
            return bool(empty.isVisible())
        except RuntimeError:
            return False

    def _library_scan_ready(self, records, scan_generation: int = -1) -> None:
        if getattr(self, '_close_requested', False):return
        if scan_generation != self._hub_scan_generation:
            self._library_trace('stale_scan_ignored', received_generation=scan_generation)
            if scan_generation == self._hub_scan_active_generation and not (isinstance(records,dict) and 'partial' in records):
                self._hub_scan_pending = False
                self._request_library_scan()
            return
        if isinstance(records, dict) and 'partial' in records:
            if scan_generation == int(getattr(self, '_hub_scan_generation', 0)):
                self._hub_library_records = records['partial']
                if self.project is None and self._hub_on_screen():
                    self._rebuild_project_library()
            return
        self._hub_scan_pending = False
        scan_again = bool(getattr(self, "_hub_scan_again", False))
        self._hub_scan_again = False
        if scan_again:
            QTimer.singleShot(0, self, self._request_library_scan)
        if records is None:
            return
        if isinstance(records, dict) and 'error' in records:
            self._library_load_state = 'failed'
            self._library_error = records['error']
            self._sync_library_message()
            return
        self._library_load_state = 'ready'
        warnings = getattr(self, '_library_read_warnings', [])
        self.hub_loading_label.setText('\n'.join(warnings))
        self.hub_loading_label.setWordWrap(True)
        self.hub_loading_label.setVisible(bool(warnings))
        self._hub_library_records = records
        self._start_library_presence(records)
        if self.project is not None:
            return
        if not self._hub_on_screen():
            # The user left the library while files were read: keep the
            # result and render it when the library is shown again.
            self._hub_rebuild_pending = True
            return
        self._rebuild_project_library()
        self._apply_library_presence()

    def _sync_library_message(self):
        if not self._hub_ui_ready:return
        display = self._hub_display_records
        state = self._library_load_state
        warning = '\n'.join(getattr(self,'_library_read_warnings',[]))
        message = self._library_error if state == 'failed' else warning
        if state == 'loading' and not display:message = tr('正在读取工程列表…')
        self.hub_loading_label.setText(message)
        self.hub_loading_label.setWordWrap(True)
        self.hub_loading_label.setVisible(bool(message))
        self.project_library_empty.setVisible(not display and state == 'ready')
        bind_text(self.project_library_empty, '没有找到匹配的工程' if self.project_search.text().strip() else '还没有工程，可导入或新建工程')

    def _start_library_presence(self, records):
        # A blocked OS stat cannot be interrupted safely. Keep at most one
        # daemon per page, time out the presentation, and never wait for it
        # on the GUI thread or enqueue overlapping probes behind it.
        self._library_presence_generation += 1
        token = self._library_presence_generation
        self._library_presence_cancel.set()
        old = self._library_presence_thread
        if old is not None and old.is_alive():
            self._library_presence_timed_out = True
            return
        self._library_presence_timed_out = False
        cancel = self._library_presence_cancel = threading.Event()
        if not getattr(self,'_library_presence_connected',False):
            self.library_presence_ready_signal.connect(self._library_presence_ready, Qt.ConnectionType.QueuedConnection)
            self._library_presence_connected = True
        started = perf_counter()
        def probe():
            values = {}
            for row in records:
                if cancel.is_set():return
                values.update(self._check_library_presence([row]))
            try:self.library_presence_ready_signal.emit(values, token)
            except RuntimeError:pass
        thread = self._library_presence_thread = threading.Thread(target=probe,name='studio-library-presence',daemon=True)
        thread.start()
        def expired():
            if token != self._library_presence_generation:return
            cancel.set()
            self._library_presence_timed_out = True
            self._library_presence_generation += 1
            self._library_trace('presence_timeout',duration_ms=round((perf_counter()-started)*1000,3))
            self._apply_library_presence()
        timer = getattr(self,'_library_presence_timer',None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        timer = self._library_presence_timer = QTimer(self)
        timer.setSingleShot(True);timer.timeout.connect(expired);timer.start(5000)
        self._library_presence_started = started

    def _library_presence_ready(self, values, token):
        if token != self._library_presence_generation or getattr(self,'_close_requested',False):return
        self._library_presence_timer.stop()
        self._library_presence = values
        self._library_trace('presence_finished',count=len(values),duration_ms=round((perf_counter()-self._library_presence_started)*1000,3))
        self._apply_library_presence()

    def _rebuild_project_library(self) -> None:
        if not self._hub_ui_ready or self._hub_rebuilding or getattr(self,'_close_requested',False):return
        self._hub_rebuilding = True
        started = perf_counter()
        try:
            self._rebuild_project_library_contents()
            self._sync_library_message()
        except Exception:
            # Failed binding never becomes the cache key for an empty view.
            self._hub_render_signature = None
            raise
        finally:
            self._hub_rebuilding = False
            self._library_trace('view_bound',index_count=len(self._hub_library_records or []),
                filtered_count=len(self._hub_display_records),submitted_count=len(self._hub_display_records),
                cards=len(self._hub_card_widgets),rows=len(self._hub_row_widgets),
                duration_ms=round((perf_counter()-started)*1000,3))

    def _rebuild_project_library_contents(self) -> None:
        if not hasattr(self, "studio_empty"):
            return
        self.studio_empty.setVisible(self.project is None)
        if self.project is not None:
            return
        records = getattr(self, "_hub_library_records", None)
        records = list(self._recent_records_unchecked() if records is None else records)
        query = self.project_search.text().strip().casefold() if hasattr(self, "project_search") else ""
        if query:
            records = [record for record in records if query in str(display_project_name(record, read=False)).casefold()
                       or query in Path(str(record.get("source_media", ""))).name.casefold()]
        sort_mode = str(self.project_sort.currentData() or "recent") if hasattr(self, "project_sort") else "recent"
        if sort_mode == "name":
            records.sort(key=lambda record: str(display_project_name(record, read=False)).casefold())
        elif sort_mode == "created":
            records.sort(key=lambda record: str(record.get("created_at", "")), reverse=True)
        else:
            records.sort(key=lambda record: (str(record.get("last_opened", "")), str(record.get("updated_at", ""))), reverse=True)
        columns, card_width, gap = self._library_grid_metrics(self._library_layout_width())
        selection_mode = bool(getattr(self, "_library_selection_mode", False))
        signature = (_library_display_signature(records), query, sort_mode, columns, card_width, theme_key(),
                     selection_mode, current_language())
        self._hub_rebuild_pending = False
        current = getattr(self, "_hub_render_signature", None)
        mode = 'list' if getattr(self,'_project_library_view_mode','card') == 'list' else 'card'
        timer = getattr(self,'_library_build_timers',{}).get(mode)
        items = self._hub_row_widgets if mode == 'list' else self._hub_card_widgets
        if signature == current and (not records or items or timer is not None and timer.isActive()):
            # Same cards: keep them (and their scroll); newer bookkeeping
            # fields of the same projects are adopted without a rebuild.
            self._hub_display_records = records
            self._update_resume_project(records[0] if records and not query else None)
            by_path={str(record.get('path')):record for record in records}
            for row in getattr(self,'_hub_row_widgets',()):
                record=by_path.get(getattr(row,'_library_item_path',''))
                meta=row.findChild(QLabel,'projectListMeta')
                if record is not None and meta is not None:bind_text(meta,self._library_row_meta(record))
            self._refresh_card_covers(by_path)
            self._sync_resume_hero_geometry()
            return
        if (current is not None and getattr(self, "_hub_card_widgets", None)
                and signature[:3] + signature[5:] == current[:3] + current[5:]
                and not getattr(self, "_hub_relayout_due", False)):
            # Only the grid width differs: a transient geometry while the
            # hub is being shown again. Re-check once the layout settled;
            # rebuild only if the width really changed (2026-10-12).
            timer = getattr(self, "_hub_relayout_timer", None)
            if timer is None:
                timer = self._hub_relayout_timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setInterval(120)

                def relayout():
                    self._hub_relayout_due = True
                    try:
                        if self.project is None and self._hub_on_screen():
                            self._rebuild_project_library()
                    finally:
                        self._hub_relayout_due = False
                timer.timeout.connect(relayout)
            timer.start()
            self._sync_resume_hero_geometry()
            return
        self._hub_render_signature = signature
        self._hub_display_records = records
        saved_scroll = None
        if hasattr(self, "project_library_scroll"):
            saved_scroll = self.project_library_scroll.verticalScrollBar().value()
        # Keep unchanged cards when one summary changes or ordering changes.
        # Only current records can survive; the small pool is bounded by the
        # previously built viewport (at most 64 cards).
        eligible={self._library_card_key(record,card_width) for record in records}
        pool={}
        old_cards=list(getattr(self,'_hub_card_widgets',()))+list(getattr(self,'_hub_reusable_cards',{}).values())
        from shiboken6 import isValid
        # A card whose row was deleted with an earlier view cannot be reused or asked for its parent.
        old_cards=[card for card in old_cards if isValid(card)]
        for card in old_cards:
            key=getattr(card,'_library_card_key',None)
            if key in eligible and key not in pool and len(pool)<64:
                parent=card.parentWidget()
                if parent is not None and parent.layout() is not None:parent.layout().removeWidget(card)
                card.hide();card.setParent(self.all_projects_host);pool[key]=card
            elif card.parentWidget() is self.all_projects_host:
                card.hide();card.deleteLater()
        self._hub_reusable_cards=pool
        while self.all_projects_layout.count():
            item = self.all_projects_layout.takeAt(0)
            if item and item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        while self.project_list_layout.count():
            item = self.project_list_layout.takeAt(0)
            if item and item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        self._hub_card_widgets = []
        self._hub_row_widgets = []
        self._hub_status_widgets = {}
        self._hub_built_views = set()
        self._library_cover_labels.clear()
        self._update_resume_project(records[0] if records and not query else None)
        self._library_build_generation = getattr(self, "_library_build_generation", 0) + 1
        for column in range(8):
            # Each grid cell contains an entire flex row, not one card. Giving
            # unused grid columns a card width doubled the minimum width.
            self.all_projects_layout.setColumnMinimumWidth(column, 0)
            self.all_projects_layout.setColumnStretch(column, 0)
        self.all_projects_heading.setVisible(True)
        self.all_projects_stack.setVisible(bool(records))
        self.project_library_empty.setVisible(not records)
        self.resume_hero.setVisible(bool(records) and not query)
        self._sync_resume_hero_geometry()
        # Only the visible view (cards or list) is built; the other one is
        # built when the user switches to it (2026-10-12).
        mode = "list" if getattr(self, "_project_library_view_mode", "card") == "list" else "card"
        self._hub_grid_metrics = (columns, card_width, gap)
        self._build_library_view(mode, saved_scroll=saved_scroll)
        self._start_library_cover_worker()
        self._set_project_library_view(mode, refresh=False)
        self._hub_viewport_width = self.project_library_scroll.viewport().width()
        self._library_update_manage_bar()

    def _refresh_card_covers(self, by_path: dict) -> None:
        """Kept cards whose cover file changed (or was only now stamped) load it again in place."""
        for card in getattr(self, '_hub_card_widgets', ()):
            record = by_path.get(getattr(card, '_library_item_path', ''))
            cover = card.findChild(QLabel, 'projectCardCover') if record is not None else None
            if cover is None:
                continue
            stamp = (record.get('cover_mtime_ns'), record.get('cover_size'))
            if getattr(cover, '_library_cover_stamp', None) != stamp:
                self._enqueue_library_cover(record, cover.width(), cover.height(), cover)

    def _build_library_view(self, view: str, *, saved_scroll=None) -> None:
        """Create one view's widgets for the displayed records in batches.

        Each turn has a 6 ms elapsed budget as well as a count bound. Build
        the visible rows first and extend near the scroll boundary. Unchanged
        cards and decoded covers survive data refreshes; generations reject
        superseded batches. Only the GUI creates widgets and QPixmaps.
        """
        records = list(getattr(self, "_hub_display_records", ()) or ())
        generation = getattr(self, "_library_build_generation", 0)
        built = getattr(self, "_hub_built_views", None)
        if built is None:
            built = self._hub_built_views = set()
        built.add(view)
        columns, card_width, gap = getattr(self, "_hub_grid_metrics", None) or self._library_grid_metrics(
            self.project_library_scroll.viewport().width())
        preferences = getattr(self, "_studio_preferences", None)
        auto_cover = (preferences() if callable(preferences) else {}).get("auto_cover", True) is not False
        pending_records = list(records)
        pending_cards: list[QToolButton] = []
        timers = getattr(self, "_library_build_timers", None)
        if timers is None:
            timers = self._library_build_timers = {}
        batch_timer = timers.get(view)
        if batch_timer is None:
            batch_timer = timers[view] = QTimer(self)
            batch_timer.setSingleShot(True)
            if view == "card":
                self._library_build_timer = batch_timer
        slots = getattr(self, "_library_build_slots", None)
        if slots is None:
            slots = self._library_build_slots = {}
        previous = slots.pop(view, None)
        if previous is not None:
            try:
                batch_timer.timeout.disconnect(previous)
            except (RuntimeError, TypeError):
                pass
        restored = [saved_scroll is None]
        target = [self._LIBRARY_PAGE]
        waiting = getattr(self, "_library_build_more", None)
        if waiting is None:
            waiting = self._library_build_more = {}
        waiting.pop(view, None)
        if not getattr(self, "_library_scroll_hooked", False) and hasattr(self, "project_library_scroll"):
            bar = self.project_library_scroll.verticalScrollBar()
            bar.valueChanged.connect(self._library_scrolled)
            bar.rangeChanged.connect(lambda _low, _high: self._library_scrolled())
            self._library_scroll_hooked = True

        def restore_scroll_once():
            if restored[0]:
                return
            bar = self.project_library_scroll.verticalScrollBar()
            if saved_scroll > bar.maximum() and pending_records:
                return  # build on until the previous position exists again
            restored[0] = True
            if saved_scroll <= bar.maximum():
                bar.setValue(saved_scroll)

        def built_count() -> int:
            return len(self._hub_card_widgets) if view == "card" else len(self._hub_row_widgets)

        def continue_or_wait() -> None:
            if built_count() < target[0] or not restored[0] or pending_cards:
                batch_timer.start(0)
            else:
                waiting[view] = (generation, target, batch_timer)

        def build_batch() -> None:
            if generation != getattr(self, "_library_build_generation", 0):
                return  # 新一次重建/筛选已接管，本批作废
            # No more than the page still needs (a started row is completed).
            size = max(1, min(self._LIBRARY_BUILD_BATCH, target[0] - built_count()))
            batch_started = perf_counter()
            for _ in range(size):
                if not pending_records:break
                record = pending_records.pop(0)
                if view == "card":
                    card = self._build_project_card(record, card_width)
                    self._hub_card_widgets.append(card)
                    pending_cards.append(card)
                else:
                    self._add_project_list_row(record)
                self._queue_library_maintenance(record, auto_cover)
                if perf_counter() - batch_started >= .006:break
            self._library_trace('cards_created',submitted_count=len(records),cards=len(self._hub_card_widgets),
                rows=len(self._hub_row_widgets),view=view,duration_ms=round((perf_counter()-batch_started)*1000,3))
            if view != "card":
                self.project_list_layout.activate()
                restore_scroll_once()
                if pending_records:
                    continue_or_wait()
                return
            # 按整行落位卡片网格
            while len(pending_cards) >= columns:
                row_cards = pending_cards[:columns]
                del pending_cards[:columns]
                row_host = QWidget(self.all_projects_host)
                row_host.setMinimumWidth(min(
                    columns * card_width + gap * max(0, columns - 1),
                    self._library_visible_content_width(),
                ))
                row_host.setMinimumHeight(row_cards[0].height())
                row_layout = QHBoxLayout(row_host)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setSpacing(gap)
                for card in row_cards:
                    row_layout.addWidget(card)
                    card.show()
                row_layout.addStretch(1)
                self.all_projects_layout.addWidget(
                    row_host, self.all_projects_layout.count(), 0)
            restore_scroll_once()
            if pending_records:
                continue_or_wait()
                return
            # 尾行
            if pending_cards:
                row_host = QWidget(self.all_projects_host)
                row_host.setMinimumWidth(min(
                    len(pending_cards) * card_width + gap * max(0, len(pending_cards) - 1),
                    self._library_visible_content_width(),
                ))
                row_host.setMinimumHeight(pending_cards[0].height())
                row_layout = QHBoxLayout(row_host)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setSpacing(gap)
                for card in pending_cards:
                    row_layout.addWidget(card)
                    card.show()
                row_layout.addStretch(1)
                self.all_projects_layout.addWidget(
                    row_host, self.all_projects_layout.count(), 0)
                pending_cards.clear()
            self.all_projects_layout.activate()
            restore_scroll_once()

        def guarded_batch():
            try:
                build_batch()
            except Exception:
                import traceback
                self._hub_render_signature = None
                self._hub_built_views.discard(view)
                self._library_load_state = 'failed'
                self._library_error = tr('工程列表显示失败，请重新进入工程库重试')
                self._sync_library_message()
                self._library_trace('view_failed',traceback=traceback.format_exc())
        batch_timer.timeout.connect(guarded_batch)
        slots[view] = guarded_batch
        # 2026-11-27: the first batch now, in this turn. Through the timer the old cards were
        # already gone and the grid was painted empty for a frame (or longer while the GUI
        # thread was busy) before the first new row arrived: a flash on every rebuild.
        guarded_batch()

    def _library_scrolled(self, _value=None) -> None:
        """Near the end of the built cards: build the next rows."""
        waiting = getattr(self, "_library_build_more", None) or {}
        view = "list" if getattr(self, "_project_library_view_mode", "card") == "list" else "card"
        entry = waiting.get(view)
        if entry is None:
            return
        generation, target, timer = entry
        if generation != getattr(self, "_library_build_generation", 0):
            waiting.pop(view, None)
            return
        scroll = self.project_library_scroll
        bar = scroll.verticalScrollBar()
        # 2026-10-22: one viewport of look-ahead built two extra pages on every
        # open. Build more only when the user scrolled close to the end, or when
        # the built cards do not fill the view (nothing to scroll yet).
        if bar.maximum() > 0 and (bar.value() == 0 or bar.maximum() - bar.value() > scroll.viewport().height() // 3):
            return
        waiting.pop(view, None)
        target[0] += self._LIBRARY_PAGE
        timer.start(0)

    def _queue_display_name(self, record: dict[str, object], widget, show) -> None:
        """Read a built card's exact name off the GUI thread, then ``show`` it.

        2026-10-22: the name needs a few fields of the project file, and the
        library parsed each whole file (up to tens of MB) on the GUI thread.
        Until it is read the card shows the library index's name."""
        from ..projects.project_display_name import name_needs_read
        path = str(record.get("path", "") or "")
        if record.get("summary_version") or record.get("_summary_loaded"):
            return
        if not path or not name_needs_read(record):
            return
        waiting = self.__dict__.setdefault("_hub_name_waiting", {})
        entries = waiting.setdefault(path, [])
        entries.append((widget, show))
        if len(entries) > 1:
            return  # already queued; the result updates every widget for it
        work = self.__dict__.get("_hub_name_queue")
        if work is None:
            import queue
            work = self._hub_name_queue = queue.SimpleQueue()
            relay = self._hub_name_relay = _NameRelay(self)
            relay.ready.connect(self._display_name_ready)

            def read_names():
                while True:
                    item = work.get()
                    if item is None:
                        return
                    try:
                        value = display_project_name(item[1])
                    except Exception:  # noqa: BLE001 - keep the provisional name
                        value = None
                    try:
                        relay.ready.emit(item[0], value if value is not None else "")
                    except RuntimeError:
                        return  # the window is gone
            threading.Thread(target=read_names, name="library-names", daemon=True).start()
        work.put((path, dict(record)))

    def _display_name_ready(self, path: str, value: str) -> None:
        from shiboken6 import isValid
        for widget, show in (self.__dict__.get("_hub_name_waiting") or {}).pop(path, ()):
            if value and isValid(widget):
                show(value)

    def _queue_library_maintenance(self, record: dict[str, object], auto_cover: bool) -> None:
        """Metadata repair / cover backfill, decided without touching media drives."""
        if bool(record.get("_needs_metadata_repair")):
            self._queue_project_metadata_repair(record)
            return
        if not auto_cover:
            return
        presence = (getattr(self, "_library_presence", None) or {}).get(str(record.get("path", "")))
        if not presence or not presence[0] or not presence[1]:
            return  # unknown until the background scan reports, or offline
        if not record.get('cover_path') or record.get('cover_mtime_ns') == 0:
            self._queue_project_cover_backfill(record)

    def _project_presence(self, record: dict[str, object]):
        path = str(record.get("path", "") or "")
        known = (getattr(self, "_library_presence", None) or {}).get(path)
        if known is not None:
            return known
        if str(record.get("status") or "") == "工程文件已移动":
            # recent_project_records() already found the project file gone.
            return False, None
        return None

    def _project_status(self, record: dict[str, object]) -> tuple[str, str]:
        if str(record.get('status','')).startswith('读取失败'):
            return tr('工程读取失败'), 'missing'
        presence = self._project_presence(record)
        if presence is None:
            if getattr(self,'_library_presence_timed_out',False):return tr('素材检查超时，可重试'), 'checking'
            # Not checked yet: the background scan reports moments later.
            return tr("正在检查…"), "checking"
        project_present, media_present = presence
        if not project_present:
            return tr("工程文件已移动"), "missing"
        if media_present is False:
            return tr("素材离线"), "offline"
        return tr("可继续"), "ready"

    def _apply_library_presence(self) -> None:
        """Update status pills in place after a scan (no card rebuild)."""
        records = {str(record.get("path", "")): record
                   for record in (getattr(self, "_hub_display_records", ()) or ())}
        from shiboken6 import isValid
        for path, widgets in list((getattr(self, "_hub_status_widgets", None) or {}).items()):
            record = records.get(path)
            if record is None:
                continue
            status_text, status_key = self._project_status(record)
            for kind, widget, extra in widgets:
                if not isValid(widget):
                    continue
                if widget.property("status") == status_key:
                    continue
                widget.setProperty("status", status_key)
                if kind == "row":
                    widget.setText("●  " + status_text)
                    widget.setAccessibleName(status_text)
                    if extra is not None and isValid(extra):
                        extra.setText(tr("继续编辑") if status_key == "ready" else tr("查看工程"))
                else:
                    widget.setText(status_text)
                    if extra is not None and isValid(extra):
                        name = display_project_name(record, read=False)
                        count = int(record.get("cue_count", 0) or 0)
                        duration = max(0, int(record.get("duration_ms", 0) or 0))
                        extra.set_project_text(tr("{name}\n{count} 条字幕 · {duration}\n{status}", name=name,
                                                  count=count, duration=_library_duration(duration),
                                                  status=status_text))
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        display = getattr(self, "_hub_display_records", None) or []
        query = self.project_search.text().strip() if hasattr(self, "project_search") else ""
        if display and not query and getattr(self, "_resume_target", "") == str(display[0].get("path", "")):
            self._update_resume_project(display[0])
        if self._hub_on_screen():
            preferences = getattr(self, "_studio_preferences", None)
            auto_cover = (preferences() if callable(preferences) else {}).get("auto_cover", True) is not False
            for record in display:
                self._queue_library_maintenance(record, auto_cover)

    def _register_status_widget(self, record, kind: str, widget, extra=None) -> None:
        registry = getattr(self, "_hub_status_widgets", None)
        if registry is None:
            registry = self._hub_status_widgets = {}
        registry.setdefault(str(record.get("path", "")), []).append((kind, widget, extra))

    @staticmethod
    def _cover_source_pixmap(record: dict[str, object]) -> QPixmap:
        cover = StudioHubMixin._library_cover_path(record)
        pixmap = QPixmap(str(cover)) if cover.is_file() else QPixmap()
        return pixmap if not pixmap.isNull() else QPixmap()

    def _hero_cover_pixmap(self, record: dict[str, object]) -> QPixmap:
        """The hero's cover, decoded once per file version at a bounded width."""
        if not str(record.get('cover_path') or ''):
            self.resume_preview_image._library_cover_request = None
            return QPixmap()
        self._enqueue_library_cover(record, _HERO_COVER_MAX_WIDTH, round(_HERO_COVER_MAX_WIDTH*9/16), self.resume_preview_image)
        key=getattr(self.resume_preview_image, '_library_cover_request', None)
        cached=getattr(self, '_library_cover_images', {}).get(key) if key else None
        return QPixmap.fromImage(cached[1]) if cached is not None else QPixmap()

    # 2026-09-18 III：工程库封面解码/缩放移出 GUI 线程。worker 产出目标
    # 尺寸 QImage（文件 IO+平滑缩放都在后台），GUI 侧只 fromImage 贴 label。
    @staticmethod
    def _library_cover_path(record):
        value = str(record.get('cover_path') or '')
        cover = Path(value)
        if value and not cover.is_absolute() and record.get('path'):
            cover = Path(str(record['path'])).resolve().parent / cover
        return cover

    def _enqueue_library_cover(self, record: dict[str, object], width: int, height: int, label) -> None:
        if not str(record.get('cover_path') or ''):
            return
        cover = self._library_cover_path(record)
        dpr = max(1.0, float(self.devicePixelRatioF()))
        key = (str(cover), round(width*dpr), round(height*dpr))
        stamp = (record.get('cover_mtime_ns'), record.get('cover_size'))
        label._library_cover_request = key
        label._library_cover_record = dict(record)
        if getattr(label,'_library_cover_stamp',None)!=stamp:label._library_cover_rechecked=None
        label._library_cover_stamp=stamp
        label._library_cover_dpr = dpr
        cached = getattr(self, '_library_cover_images', {}).get(key)
        if cached is not None and (stamp[0] is None or cached[0] == stamp):
            self._set_library_cover(label, cached[1])
            return
        labels = self._library_cover_labels.setdefault(key, [])
        if label not in labels:labels.append(label)
        queue = getattr(self, "_library_cover_queue", None)
        if queue is None:
            import queue as _queue
            queue = self._library_cover_queue = _queue.Queue()
            self._library_cover_queued = set()
        if key not in self._library_cover_queued and queue.qsize() < 400:
            self._library_cover_queued.add(key)
            queue.put(key)

    def _start_library_cover_worker(self) -> None:
        if getattr(self, "_library_cover_thread", None) is not None:
            return
        if not hasattr(self, "library_cover_ready_signal"):
            return
        if getattr(self, "_library_cover_queue", None) is None:
            import queue as _queue
            self._library_cover_queue = _queue.Queue()
            self._library_cover_queued = set()
        self.library_cover_ready_signal.connect(self._on_library_cover_ready)
        queue = self._library_cover_queue

        def worker():
            from PySide6.QtGui import QImage, Qt as _Qt
            while True:
                key = queue.get()
                if key is None:
                    return
                path, width, height = key
                try:
                    stat = Path(path).stat()
                    stamp = f'{stat.st_mtime_ns}:{stat.st_size}'
                    image = QImage(path)
                    if not image.isNull():
                        image = image.scaled(
                            width, height,
                            _Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                            _Qt.TransformationMode.SmoothTransformation,
                        )
                        after=Path(path).stat()
                        if stamp!=f'{after.st_mtime_ns}:{after.st_size}':
                            queue.put(key)
                            continue
                        image.setText('source_stamp', stamp)
                    self.library_cover_ready_signal.emit(path, width, height, image)
                except OSError:
                    self.library_cover_ready_signal.emit(path, width, height, QImage())
                except RuntimeError:
                    pass  # 页面关闭后信号对象可能已析构

        import threading as _threading
        thread = _threading.Thread(target=worker, name="studio-library-covers", daemon=True)
        self._library_cover_thread = thread
        thread.start()

    def _on_library_cover_ready(self, path: str, width: int, height: int, image) -> None:
        from PySide6.QtGui import QImage, QPixmap
        key = (str(path), int(width), int(height))
        getattr(self, '_library_cover_queued', set()).discard(key)
        if not isinstance(image, QImage) or image.isNull():
            labels = getattr(self, '_library_cover_labels', {}).pop(key, [])
            from collections import OrderedDict
            retries = self.__dict__.setdefault('_cover_decode_retries', OrderedDict())
            for label in labels:
                record = getattr(label, '_library_cover_record', {})
                stamp = (record.get('cover_mtime_ns'), record.get('cover_size'))
                if (record.get('path') and retries.get(str(path)) != stamp
                        and not getattr(self, '_close_requested', False)):
                    retries[str(path)] = stamp
                    retries.move_to_end(str(path))
                    while len(retries) > 128:
                        retries.popitem(last=False)
                    self._queue_project_cover_backfill(record)
            return
        from collections import OrderedDict
        try:
            modified,size=map(int,image.text('source_stamp').split(':'))
        except (ValueError,TypeError):
            getattr(self, '_library_cover_labels', {}).pop(key, None)
            return
        cache = getattr(self, '_library_cover_images', None)
        if cache is None:
            cache = self._library_cover_images = OrderedDict()
        cache[key] = ((modified, size), image)
        cache.move_to_end(key)
        self._library_cover_bytes = sum(int(entry[1].sizeInBytes()) for entry in cache.values())
        while cache and (len(cache) > _COVER_CACHE_ENTRIES or self._library_cover_bytes > _COVER_CACHE_BYTES):
            _old_key, (_stamp, old_image) = cache.popitem(last=False)
            self._library_cover_bytes -= int(old_image.sizeInBytes())
        labels = getattr(self, "_library_cover_labels", {}).pop(key, None) or []
        from shiboken6 import isValid
        retry=[]
        for label in labels:
            if isValid(label) and getattr(label, '_library_cover_request', None) == key:
                expected=getattr(label,'_library_cover_stamp',None)
                if (expected and expected[0] and expected!=(modified,size)
                        and getattr(label,'_library_cover_rechecked',None)!=expected):
                    label._library_cover_rechecked=expected;retry.append(label);continue
                self._set_library_cover(label, image)
        if retry:
            self._library_cover_labels[key]=retry
            if key not in self._library_cover_queued:
                self._library_cover_queued.add(key);self._library_cover_queue.put(key)

    def _set_library_cover(self, label, image):
        pixmap=QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(getattr(label, '_library_cover_dpr', 1.0))
        label._project_cover=image
        if label is getattr(self, 'resume_preview_image', None):
            self._resume_has_cover=True
            self._resume_cover_aspect=max(.5,image.width()/max(1,image.height()))
            label.set_cover(pixmap)
            self._sync_resume_hero_geometry()
        else:label.setPixmap(pixmap)

    @staticmethod
    def _placeholder_cover(width: int, height: int) -> QPixmap:
        active = theme_definition(theme_key())
        pixmap = QPixmap(max(1, width), max(1, height))
        pixmap.fill(QColor(active.panel))
        painter = QPainter(pixmap)
        painter.setPen(QColor(active.accent))
        from ..design.typography import heavy_font
        painter.setFont(heavy_font(QFont("Source Han Sans SC Heavy", max(15, min(28, width // 12)))))
        painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "CC")
        painter.end()
        return pixmap

    @staticmethod
    def _cover_pixmap(record: dict[str, object], width: int, height: int) -> QPixmap:
        pixmap = StudioHubMixin._cover_source_pixmap(record)
        if pixmap.isNull():
            pixmap = StudioHubMixin._placeholder_cover(width, height)
        return pixmap.scaled(
            QSize(max(1, width), max(1, height)),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )

    def _library_card_key(self,record,width):
        return (_library_display_signature([record]),width,theme_key(),current_language(),
                bool(getattr(self,'_library_selection_mode',False)))

    def _library_row_meta(self,record):
        bits=[tr('{count} 条字幕',count=int(record.get('cue_count') or 0)),
              _library_duration(int(record.get('duration_ms') or 0)),
              Path(str(record.get('source_media') or '')).name or tr('无源媒体')]
        edited=self._library_edited_time(record)
        if edited:bits.append(tr('编辑 {time}',time=edited))
        return join_text(bits)

    def _build_project_card(self, record: dict[str, object], card_width: int) -> QToolButton:
        key=self._library_card_key(record,card_width)
        reused=getattr(self,'_hub_reusable_cards',{}).pop(key,None)
        if reused is not None:
            from shiboken6 import isValid
            if not isValid(reused):reused=None
        if reused is not None:
            status=reused.findChild(QLabel,'projectCardStatus')
            if status is not None:self._register_status_widget(record,'card',status,reused)
            cover=reused.findChild(QLabel,'projectCardCover')
            if cover is not None:self._enqueue_library_cover(record,cover.width(),cover.height(),cover)
            return reused
        path = Path(str(record.get("path", "")))
        source_path = Path(str(record.get("source_media") or ""))
        name = display_project_name(record, read=False)
        count = int(record.get("cue_count", 0) or 0)
        duration = max(0, int(record.get("duration_ms", 0) or 0))
        status_text, status_key = self._project_status(record)
        cover_width = max(220, card_width - 20)
        cover_height = round(cover_width * 9 / 16)
        # Thumbnail keeps 16:9 and lands at ~58% of the fixed card height;
        # the remaining block holds the two-line title, meta and actions.
        card = _ProjectCard()
        card._library_card_key=key
        card.setObjectName("recentProjectCard")
        card.setCursor(Qt.CursorShape.PointingHandCursor)
        card.setFixedSize(card_width, cover_height + 168)
        card.set_project_text(tr("{name}\n{count} 条字幕 · {duration}\n{status}", name=name, count=count, duration=_library_duration(duration), status=status_text))
        bind_text(card, join_text([name, str(source_path) if source_path.name else tr("无源媒体"), str(path)], "\n"), property="toolTip")
        card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        card.customContextMenuRequested.connect(lambda _pos, target=str(path): self._recent_project_menu(target))
        card._library_item_path = str(path)
        card.pressed.connect(card.repaint)
        card.clicked.connect(
            lambda checked=False, target=str(path): self._library_item_clicked(target, checked, card)
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        media = QFrame()
        media.setObjectName("projectCardMedia")
        media_layout = QGridLayout(media)
        media_layout.setContentsMargins(0, 0, 0, 0)
        media_layout.setSpacing(0)
        cover_label = QLabel()
        cover_label.setObjectName("projectCardCover")
        cover_label.setFixedSize(cover_width, cover_height)
        cover_label.setPixmap(self._placeholder_cover(cover_width, cover_height))
        cover_label.setScaledContents(True)
        self._enqueue_library_cover(record, cover_width, cover_height, cover_label)
        media_layout.addWidget(cover_label, 0, 0)
        status = QLabel(status_text)
        status.setObjectName("projectCardStatus")
        status.setProperty("status", status_key)
        status.setFixedHeight(24)
        media_layout.addWidget(status, 0, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._register_status_widget(record, "card", status, card)
        layout.addWidget(media)
        metrics = QFontMetrics(card.font())
        title = user_text(QLabel(metrics.elidedText(name, Qt.TextElideMode.ElideRight, cover_width)))
        title.setObjectName("projectCardTitle")
        title.setWordWrap(True)
        title.setFixedHeight(max(42, metrics.lineSpacing() * 2 + 4))
        layout.addWidget(title)

        def show_name(value: str) -> None:
            title.setText(metrics.elidedText(value, Qt.TextElideMode.ElideRight, cover_width))
            card.set_project_text(tr("{name}\n{count} 条字幕 · {duration}\n{status}", name=value, count=count,
                                     duration=_library_duration(duration), status=status_text))
            bind_text(card, join_text([value, str(source_path) if source_path.name else tr("无源媒体"), str(path)], "\n"),
                      property="toolTip")
        self._queue_display_name(record, card, show_name)
        media_name = metrics.elidedText(source_path.name or tr("无源媒体"), Qt.TextElideMode.ElideRight, cover_width)
        meta = bind_text(QLabel(), '{count} 条字幕 · {value1} · {media_name}', count=count, value1=_library_duration(duration), media_name=media_name)
        meta.setObjectName("projectCardMeta")
        meta.setFixedHeight(20)
        layout.addWidget(meta)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        open_button = QPushButton("继续编辑")
        open_button.setObjectName("projectCardOpen")
        from ..design.presentation import button_role
        button_role(open_button, 'primary', icon='fa5s.play')
        open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        open_button.setMinimumHeight(34)
        open_button.pressed.connect(open_button.repaint)
        open_button.clicked.connect(lambda _checked=False, target=str(path): self._open_recent_project_card(target, card))
        actions.addWidget(open_button)
        actions.addStretch(1)
        more = QToolButton()
        more.setObjectName("projectCardMore")
        install_themed_icon(more, "fa5s.ellipsis-h", "muted")
        self._bind_recent_menu(more, str(path))
        actions.addWidget(more)
        layout.addLayout(actions)
        if bool(getattr(self, "_library_selection_mode", False)):
            selected = getattr(self, "_library_selected_paths", None) or set()
            card.setCheckable(True)
            card.setChecked(str(path) in selected)
            open_button.setEnabled(False)
            more.setEnabled(False)
        return card

    @staticmethod
    def _library_edited_time(record: dict[str, object]) -> str:
        """最近编辑时间的短形态（本地时区 MM-DD HH:MM），读不到留空。"""
        from datetime import datetime

        for key in ("last_opened", "modified", "updated_at"):
            raw = str(record.get(key) or "")
            if not raw:
                continue
            try:
                stamp = datetime.fromisoformat(raw)
            except ValueError:
                continue
            if stamp.tzinfo is not None:
                stamp = stamp.astimezone()
            return stamp.strftime("%m-%d %H:%M")
        return ""

    def _add_project_list_row(self, record: dict[str, object]) -> None:
        """整行可打开；信息居左，状态和继续编辑动作在右侧居中对齐。"""
        path = Path(str(record.get("path", "")))
        source_path = Path(str(record.get("source_media") or ""))
        name = display_project_name(record, read=False)
        count = int(record.get("cue_count", 0) or 0)
        duration = max(0, int(record.get("duration_ms", 0) or 0))
        status_text, status_key = self._project_status(record)
        row = QToolButton()
        row.setObjectName("projectListRow")
        # QToolButton 默认 Fixed 尺寸策略会把整行压成 sizeHint 宽（~20px 塌陷）；
        # 行必须横向铺满、高度由内容+QSS min-height 决定。
        row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row.setMinimumHeight(76)
        row.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(row, '{name}\n{value1}\n{path}\n点击任意位置继续编辑', property='toolTip', name=name, value1=source_path if source_path.name else tr("无源媒体"), path=path)
        row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        row.customContextMenuRequested.connect(
            lambda _pos, target=str(path): self._recent_project_menu(target)
        )
        row._library_item_path = str(path)
        row.clicked.connect(
            lambda checked=False, target=str(path): self._library_item_clicked(target, checked, row)
        )
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(14)
        cover = QLabel()
        cover.setObjectName("projectCardCover")
        cover.setFixedSize(104, 58)
        cover.setPixmap(self._placeholder_cover(104, 58))
        cover.setScaledContents(True)
        self._enqueue_library_cover(record, 104, 58, cover)
        layout.addWidget(cover, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(4)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title = user_text(QLabel(name))
        title.setObjectName("projectListTitle")
        title.setWordWrap(False)
        title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        title_row.addWidget(title, 1)

        def show_name(value: str) -> None:
            title.setText(value)
            bind_text(row, '{name}\n{value1}\n{path}\n点击任意位置继续编辑', property='toolTip', name=value,
                      value1=source_path if source_path.name else tr("无源媒体"), path=path)
        self._queue_display_name(record, row, show_name)
        status = QLabel(status_text)
        status.setObjectName("projectRowStatus")
        status.setProperty("status", status_key)
        status.setText("●  " + status_text)
        status.setAccessibleName(status_text)
        text.addLayout(title_row)
        meta_bits = [
            tr("{count} 条字幕", count=count),
            _library_duration(duration),
            source_path.name or tr("无源媒体"),
        ]
        edited = self._library_edited_time(record)
        if edited:
            meta_bits.append(tr("编辑 {time}", time=edited))
        meta = bind_text(QLabel(), join_text(meta_bits))
        meta.setObjectName("projectListMeta")
        meta.setWordWrap(False)
        text.addWidget(meta)
        layout.addLayout(text, 1)
        layout.addWidget(status, 0, Qt.AlignmentFlag.AlignVCenter)
        open_button = QPushButton("继续编辑" if status_key == "ready" else "查看工程")
        open_button.setObjectName("projectRowOpen")
        self._register_status_widget(record, "row", status, open_button)
        install_themed_icon(open_button, "fa5s.arrow-right", "primary")
        open_button.setAccessibleName(f"{open_button.text()} {name}")
        open_button.setCursor(Qt.CursorShape.PointingHandCursor)
        open_button.setMinimumHeight(32)
        bind_text(open_button, '继续编辑该工程', property='toolTip')
        open_button.clicked.connect(
            lambda _checked=False, target=str(path): self._open_recent_project_card(target, row)
        )
        layout.addWidget(open_button, 0, Qt.AlignmentFlag.AlignVCenter)
        more = QToolButton()
        more.setObjectName("projectCardMore")
        install_themed_icon(more, "fa5s.ellipsis-h", "muted")
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(more, '更多操作', property='toolTip')
        self._bind_recent_menu(more, str(path))
        layout.addWidget(more, 0, Qt.AlignmentFlag.AlignVCenter)
        if bool(getattr(self, "_library_selection_mode", False)):
            selected = getattr(self, "_library_selected_paths", None) or set()
            row.setCheckable(True)
            row.setChecked(str(path) in selected)
            open_button.setEnabled(False)
            more.setEnabled(False)
        row_widgets = getattr(self, "_hub_row_widgets", None)
        if row_widgets is None:
            row_widgets = self._hub_row_widgets = []
        row_widgets.append(row)
        self.project_list_layout.addWidget(row)

    def _update_resume_project(self, record: dict[str, object] | None) -> None:
        if not hasattr(self, "resume_title"):
            return
        if not record:
            self.resume_preview_image._library_cover_request = None
            self._resume_has_cover = False
            self._resume_target = ""
            bind_text(self.resume_title, '还没有打开过工程')
            bind_text(self.resume_meta, '导入视频或打开 .2byteproj，开始你的第一批字幕。')
            bind_text(self.resume_status, '等待开始')
            if hasattr(self, "resume_status_pill"):
                self.resume_status_pill.hide()
            self.resume_continue_button.setEnabled(False)
            self.resume_details_button.setEnabled(False)
            self._resume_cover_aspect = 16 / 9
            self.resume_preview_image.set_cover(self._placeholder_cover(640, 360))
            self._sync_resume_hero_geometry()
            return
        path = Path(str(record.get("path", "")))
        source_path = Path(str(record.get("source_media") or ""))
        name = display_project_name(record, read=False)
        count = int(record.get("cue_count", 0) or 0)
        duration = max(0, int(record.get("duration_ms", 0) or 0))
        status_text, status_key = self._project_status(record)
        progress = record.get("review_progress")
        self._resume_target = str(path)
        user_text(self.resume_title).setText(name)
        if isinstance(progress, (int, float)):
            bind_text(self.resume_meta, '{count} 条字幕 · {value1} · {progress_text}', count=count,
                      value1=_library_duration(duration), progress_text=tr("复核 {percent}%", percent=int(progress)))
        elif hasattr(self, "resume_status_pill"):
            # The state is already the pill below; do not repeat it here.
            edited = self._library_edited_time(record)
            if edited:
                bind_text(self.resume_meta, '{count} 条字幕 · {value1} · 上次编辑 {edited}', count=count,
                          value1=_library_duration(duration), edited=edited)
            else:
                bind_text(self.resume_meta, '{count} 条字幕 · {value1}', count=count, value1=_library_duration(duration))
        else:
            bind_text(self.resume_meta, '{count} 条字幕 · {value1} · {progress_text}', count=count,
                      value1=_library_duration(duration), progress_text=status_text)
        if hasattr(self, "resume_status_pill"):
            self.resume_status_pill.setText(status_text)
            self.resume_status_pill.setProperty("status", status_key)
            self.resume_status_pill.style().unpolish(self.resume_status_pill)
            self.resume_status_pill.style().polish(self.resume_status_pill)
            self.resume_status_pill.show()
            user_text(self.resume_status).setText(source_path.name or tr("无源媒体"))
        else:
            bind_text(self.resume_status, join_text([status_text, source_path.name or tr("无源媒体")]))
        enabled = bool(str(path))
        self.resume_continue_button.setEnabled(enabled)
        self.resume_details_button.setEnabled(enabled)
        source = self._hero_cover_pixmap(record)
        self._resume_has_cover = not source.isNull()
        if source.isNull():
            source = self._placeholder_cover(640, 360)
            self._resume_cover_aspect = 16 / 9
        else:
            self._resume_cover_aspect = max(0.5, source.width() / max(1, source.height()))
        self.resume_preview_image.set_cover(source)
        self._sync_resume_hero_geometry()

    def _set_project_library_view(self, mode: str, *, refresh: bool = True) -> None:
        mode = "list" if str(mode) == "list" else "card"
        self._project_library_view_mode = mode
        if hasattr(self, "all_projects_stack"):
            self.all_projects_stack.setCurrentIndex(1 if mode == "list" else 0)
        if hasattr(self, "project_card_view_button"):
            self.project_card_view_button.setChecked(mode == "card")
        if hasattr(self, "project_list_view_button"):
            self.project_list_view_button.setChecked(mode == "list")
        built = getattr(self, "_hub_built_views", None)
        if (built is not None and mode not in built and getattr(self, "_hub_render_signature", None) is not None
                and hasattr(self, "all_projects_layout") and getattr(self, "project", None) is None):
            self._build_library_view(mode)
        if hasattr(self, "all_projects_layout") and mode == "card":
            self.all_projects_layout.activate()
            self.all_projects_layout.setGeometry(self.all_projects_host.rect())
        if hasattr(self, "project_list_layout") and mode == "list":
            self.project_list_layout.activate()
            self.project_list_layout.setGeometry(self.project_list_host.rect())
        if refresh and hasattr(self, "project") and self.project is None:
            self._refresh_studio_empty_state()

    def _show_recent_project_details(self, target: str) -> None:
        path = Path(str(target)).expanduser()
        records = [item for item in self._project_library_records() if str(item.get("path", "")) == str(path)]
        record = records[0] if records else {"name": path.stem, "path": str(path)}
        count = int(record.get("cue_count", 0) or 0)
        duration = max(0, int(record.get("duration_ms", 0) or 0))
        source = str(record.get("source_media") or "无源媒体")
        width = int(record.get("width", 0) or 0)
        height = int(record.get("height", 0) or 0)
        updated = str(record.get("updated_at") or "未知")
        resolution = f"{width} × {height}" if width and height else "未知"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        bind_text(box, '工程详情', property='windowTitle')
        box.setText(display_project_name(record, read=False))
        bind_text(box, '媒体：{value0}\n分辨率：{value1}\n视频时长：{value2}\n字幕条数：{value3}\n最后编辑：{value4}\n工程路径：{value5}', property='informativeText', value0=Path(source).name if source != '无源媒体' else tr(source), value1=resolution, value2=_library_duration(duration), value3=count, value4=updated, value5=path)
        apply_secondary_surface_theme(box)
        box.exec()

    def _project_library_records(self) -> list[dict[str, object]]:
        """Merge recent metadata with every project in the canonical library.

        Versioned summaries are reused by file stamp. Missing/old summaries
        are projected without constructing captions, evidence or recovery
        documents. The first screen can show provisional filenames while
        backfill runs; restoration decisions belong to opening the project.
        """
        self._library_read_warnings = []
        scan_generation = int(getattr(self, '_hub_scan_generation', 0))
        index = load_library_index(diagnostics=self._library_read_warnings)
        index_dirty = False

        def cached_summary(resolved: str, stat) -> dict[str, object] | None:
            entry = index.get(resolved)
            if library_index_entry_stale(entry, stat) or not entry.get("summary_version"):
                return None
            summary = {key: entry[key] for key in _LIBRARY_INDEX_SUMMARY_KEYS if key in entry}
            summary["_needs_metadata_repair"] = bool(entry.get("needs_metadata_repair"))
            summary["_summary_loaded"] = True
            summary["_file_version"] = (int(stat.st_size),int(stat.st_mtime_ns))
            return summary

        recent = self.recent_project_records()
        merged: list[dict[str, object]] = []
        seen: set[str] = set()
        library_root = project_library_root().resolve()

        def internal_snapshot(path: Path) -> bool:
            # An explicitly configured library may itself live under a temp
            # parent (portable runs/tests). Filter its internal subfolders,
            # not the caller's choice of ancestor directory.
            resolved = path.resolve()
            if not resolved.is_relative_to(library_root):
                resolved = path
            return _internal_project_snapshot(resolved, library_root)

        def enrich(record: dict[str, object], project_path: Path) -> dict[str, object]:
            nonlocal index_dirty
            resolved = str(project_path.resolve())
            try:
                stat = project_path.stat()
            except OSError:
                stat = None
            cached = cached_summary(resolved, stat)
            if cached is not None:
                record.update(cached)
                cover = self._library_cover_path(record)
                try:
                    if not record.get("cover_path"):raise FileNotFoundError()
                    cover_stat=cover.stat()
                    record.update(cover_mtime_ns=cover_stat.st_mtime_ns,cover_size=cover_stat.st_size)
                except OSError:record.update(cover_mtime_ns=0,cover_size=0)
                return record
            from ..projects.project_summary import read_project_summary
            summary = read_project_summary(project_path, record)
            needs_repair = False
            after = project_path.stat()
            if stat is None or (stat.st_ino, stat.st_mtime_ns, stat.st_size) != (after.st_ino, after.st_mtime_ns, after.st_size):
                self._hub_scan_again = True
                return record
            record.update(summary)
            record["_needs_metadata_repair"] = bool(needs_repair)
            record["_summary_loaded"] = True
            if stat is not None:
                record['_file_version']=(int(stat.st_size),int(stat.st_mtime_ns))
                entry = {
                    "mtime_ns": int(stat.st_mtime_ns),
                    "size": int(stat.st_size),
                    "needs_metadata_repair": bool(needs_repair),
                }
                entry.update({key: summary.get(key) for key in _LIBRARY_INDEX_SUMMARY_KEYS})
                index[resolved] = entry
                index_dirty = True
            return record

        provisional = [dict(row) for row in recent]
        provisional_seen = {str(row.get('path')) for row in provisional}
        if not index:
            for folder, dirs, names in os.walk(library_root):
                dirs[:] = [d for d in dirs if d.casefold() not in _INTERNAL_PROJECT_DIRS]
                for name in names:
                    path = Path(folder) / name
                    if name.lower().endswith('.2byteproj') and str(path) not in provisional_seen:
                        provisional.append({'path': str(path), 'name': path.stem, '_summary_pending': True})
            if provisional:
                try:self.library_records_ready_signal.emit({'partial': provisional}, scan_generation)
                except (AttributeError, RuntimeError):pass

        for recent_index, item in enumerate(recent):
            path = str(item.get("path", ""))
            project_path = Path(path).expanduser() if path else None
            if project_path is not None and internal_snapshot(project_path):
                continue
            resolved = str(project_path.resolve()) if project_path and project_path.exists() else path
            if path and resolved not in seen:
                record = dict(item)
                record["path"] = resolved
                if project_path.is_file():
                    try:
                        enrich(record, project_path)
                    except (OSError, ValueError, TypeError):
                        pass
                # Legacy recent records predate the explicit timestamp. Their
                # persisted order is still valid recency metadata.
                record.setdefault("last_opened", str(record.get("modified", "")) or f"9999-recent-{9999 - recent_index:04d}")
                merged.append(record)
                seen.add(resolved)
        def walk_error(error):
            raise error
        try:
            library_root.stat()
            candidates = sorted(
                (Path(folder) / name for folder, _dirs, names in os.walk(library_root, onerror=walk_error)
                 for name in names if name.lower().endswith('.2byteproj')),
                key=lambda path: path.stat().st_mtime_ns,
                reverse=True,
            )
        except FileNotFoundError as exc:
            # A fresh library has no directory yet. Removing its last recent
            # external/missing project must still produce the empty state.
            # An unavailable drive remains an actionable read error.
            if not Path(library_root.anchor).is_dir():
                raise OSError(f'{library_root}：{exc}') from exc
            candidates = []
        except OSError as exc:
            raise OSError(f'{library_root}：{exc}') from exc
        for path in candidates:
            if internal_snapshot(path):
                continue
            resolved = str(path.resolve())
            if resolved in seen:
                continue
            try:
                record = enrich({
                    "path": resolved,
                    "name": path.stem,
                    "last_opened": "",
                }, path)
            except (OSError, ValueError, TypeError) as exc:
                record = {"path": resolved, "name": path.stem, "cue_count": 0, "source_media": ""}
                record['status'] = f'读取失败：{exc}'
                self._library_read_warnings.append(f'工程读取失败：{path.name}（{exc}）')
            merged.append(record)
            seen.add(resolved)

        deduplicated = _dedupe_library_records(merged)
        if index_dirty and not self._library_read_warnings:
            with _LIBRARY_INDEX_LOCK:
                if scan_generation == int(getattr(self, '_hub_scan_generation', 0)):
                    latest=load_library_index()
                    for path, entry in index.items():
                        try:stat=Path(path).stat()
                        except OSError:continue
                        if not library_index_entry_stale(entry,stat):latest[path]=entry
                    save_library_index(latest)
        return deduplicated

    def _library_records_from_index(self) -> list[dict[str, object]] | None:
        """First-paint records straight from the persisted index (no parsing).

        Merges recent entries with cached summaries; projects absent from the
        index fall back to their persisted recent fields (or basic path info),
        and the background scan refreshes them moments later.
        """
        # 2026-10-12: built exactly like the background scan builds an
        # unchanged library (same fields, order, filtering and dedupe), so the
        # scan result compares equal and does not rebuild every card. No file
        # system checks here: those run in the scan thread.
        index = load_library_index()
        if not index:
            return None
        library_root = Path(os.path.abspath(project_library_root()))
        root_key = os.path.normcase(str(library_root)).rstrip("\\/") + os.sep

        def summary(entry: dict[str, object]) -> dict[str, object]:
            values = {key: entry[key] for key in _LIBRARY_INDEX_SUMMARY_KEYS if key in entry}
            values["_needs_metadata_repair"] = bool(entry.get("needs_metadata_repair"))
            values["_summary_loaded"] = True
            values['_file_version']=(int(entry.get('size',-1)),int(entry.get('mtime_ns',-1)))
            return values

        merged: list[dict[str, object]] = []
        seen: set[str] = set()
        for recent_index, item in enumerate(self._recent_records_unchecked()):
            path = str(item.get("path", ""))
            if not path:
                continue
            resolved = os.path.abspath(os.path.expanduser(path))
            if _internal_project_snapshot(Path(resolved), library_root) or resolved in seen:
                continue
            record = dict(item)
            record["path"] = resolved
            entry = index.get(resolved)
            if isinstance(entry, dict):
                record.update(summary(entry))
            record.setdefault("last_opened", str(record.get("modified", "")) or f"9999-recent-{9999 - recent_index:04d}")
            merged.append(record)
            seen.add(resolved)
        library_entries = sorted(
            ((key, entry) for key, entry in index.items()
             if key not in seen and isinstance(entry, dict)
             and os.path.normcase(key).startswith(root_key)
             and not _internal_project_snapshot(Path(key), library_root)),
            key=lambda item: int(item[1].get("mtime_ns", 0) or 0),
            reverse=True,
        )
        for resolved, entry in library_entries:
            record = {"path": resolved, "name": Path(resolved).stem, "last_opened": ""}
            record.update(summary(entry))
            merged.append(record)
            seen.add(resolved)
        return _dedupe_library_records(merged) or None

    def _recent_records_unchecked(self) -> list[dict[str, object]]:
        """recent_project_records() without its per-file existence checks."""
        try:
            payload = json.loads(studio_settings_path().read_text(encoding="utf-8"))
            recent = payload.get("recent_projects", []) if isinstance(payload, dict) else []
        except (OSError, ValueError, TypeError):
            recent = []
        records: list[dict[str, object]] = []
        for item in recent:
            record = dict(item) if isinstance(item, dict) else {"path": str(item)}
            path = Path(str(record.get("path", "")))
            record.setdefault("name", path.stem)
            record.setdefault("source_media", "")
            record.setdefault("modified", "")
            record.setdefault("cue_count", 0)
            record.setdefault("cover_path", "")
            record.setdefault("pinned", False)
            records.append(record)
        return records

    def _open_recent_project_card(self, target: str, source_widget=None) -> None:
        """Card-level entry point; keeps the canonical path and reports progress."""
        from ..design.transitions import visible_global_rect
        # The opening starts from the project's own picture: the clicked card's, or the one at the top.
        cover = (source_widget.findChild(QLabel, 'projectCardCover') if source_widget is not None
                 else getattr(self, 'resume_preview_image', None))
        origin = visible_global_rect(cover) if cover is not None else QRect()
        if origin.isEmpty():
            origin = visible_global_rect(source_widget) if source_widget is not None else None
        loading = getattr(self.window(), '_studio_loading_session', None)
        if loading is not None:
            loading.view.clicked_cover = str(target), getattr(cover, '_project_cover', None)
        project_path = Path(str(target)).expanduser()
        self._studio_trace("RECENT_CLICK", card_id=str(project_path.stem), project_path=str(project_path))
        self._studio_trace("OPEN_REQUEST", project_path=str(project_path))
        self._studio_trace("OPEN_VALIDATE", exists=project_path.is_file(), readable=os.access(project_path, os.R_OK))
        if not project_path.is_file():
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            bind_text(box, '工程文件已移动', property='windowTitle')
            bind_text(box, '找不到工程文件：\n{project_path}\n\n可以重新定位工程，或从最近记录移除。', project_path=project_path)
            locate = box.addButton("重新定位工程", QMessageBox.ButtonRole.AcceptRole)
            remove = box.addButton("从最近记录移除", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            apply_secondary_surface_theme(box)
            box.exec()
            if box.clickedButton() is locate:
                self.open_project_dialog()
            elif box.clickedButton() is remove:
                self._remove_recent_project_metadata(str(project_path))
            return
        # 2026-12-18 (user: nothing could be clicked after opening a project and closing it at once):
        # the library used to be disabled here until an opening succeeded or failed, and one that was
        # cancelled, declined or left waiting for a save never enabled it again. The loading cover
        # already takes every click while a project opens, so the library keeps its own state.
        host = self.window()
        if host is not self and hasattr(host, "open_studio_project"):
            host.open_studio_project(str(project_path), mode="edit", source="recent_card", motion_origin=origin)
        else:
            bind_text(self.hub_loading_label, '正在打开工程…')
            self.hub_loading_label.show()
            self.hub_loading_label.repaint()
            self.open_project(project_path)

    def _remove_recent_project_metadata(self, target: str) -> None:
        self._remove_recent_project_metadata_batch({str(target)})

    def _set_hub_toolbar_mode(self, hub: bool) -> None:
        """Keep project-only actions out of the project-free Hub header."""
        app=QApplication.instance()
        gate=getattr(self,'_readiness',None)
        if app is not None:
            from ..design.app_events import listen, unlisten
            if hub and getattr(self,'_event_filter_installed',False):
                unlisten(self);self._event_filter_installed=False
            elif not hub and not getattr(gate,'active',False) and not getattr(self,'_event_filter_installed',False):
                listen(self,self._APP_EVENT_TYPES);self._event_filter_installed=True
        layers = getattr(self, "workspace_layers", None)
        if layers is not None:
            owner = self.window()
            target = self.studio_empty if hub else self.workspace_splitter
            host = getattr(self, 'workspace_host', None)
            cover = getattr(getattr(owner, '_studio_loading_session', None), 'view', None)
            if (host is not None and host.isVisible() and layers.currentWidget() is not target
                    and not (cover is not None and cover.isVisible())):
                from ..design.transitions import content_change
                with content_change(host):
                    layers.setCurrentWidget(target)
            else:
                layers.setCurrentWidget(target)
            if getattr(owner, '_studio_page_instance', None) is self:
                from ..app.bunny_resident import refresh_visibility
                refresh_visibility(owner, navigation=True)
        video = getattr(self, "video", None)
        if video is not None:
            video.set_navigation_visible(not hub and self.isVisible())
        if hub and hasattr(self, "teach_banner"):
            self.teach_banner.hide()
        if hasattr(self, "studio_toolbar") and self.studio_toolbar.property("hubMode") != bool(hub):
            self.studio_toolbar.setProperty("hubMode", bool(hub))
            self.studio_toolbar.style().unpolish(self.studio_toolbar)
            self.studio_toolbar.style().polish(self.studio_toolbar)
        active = theme_definition(theme_key())
        icon_role = "muted" if hub else "primary"
        for button, icon_name in (
            (getattr(self, "studio_back_button", None), "fa5s.arrow-left"),
            (getattr(self, "studio_home_button", None), "fa5s.home"),
            (getattr(self, "studio_library_button", None), "fa5s.th-large"),
            (getattr(self, "studio_open_button", None), "fa5s.folder-open"),
            (getattr(self, "studio_hub_settings_button", None), "fa5s.cog"),
        ):
            if button is not None and button.property("hubIconRole") != theme_key()+":"+icon_role:
                install_themed_icon(button, icon_name, icon_role)
                button.setProperty("hubIconRole", theme_key()+":"+icon_role)
        hidden = getattr(self, "_hub_toolbar_hidden", ())
        for widget in hidden:
            if widget is not None:
                widget.setVisible(not hub)
        # Application settings are a global preference, reachable from the
        # editor as well as the project library.
        if hasattr(self, "studio_hub_settings_button"):
            self.studio_hub_settings_button.setVisible(True)
        if hasattr(self, "studio_library_button"):
            self.studio_library_button.setVisible(True)
        if hasattr(self, "_sync_navigation_chrome"):
            self._sync_navigation_chrome()
        for widget in getattr(self, '_studio_toolbar_overflow_widgets', ()):
            widget.hide()

    def _show_hub_preferences(self) -> None:
        from ..app.application_settings import open_application_settings

        open_application_settings(
            self,
            on_saved=self._after_application_settings_saved,
            reset_layout=self._reset_studio_layout_preferences,
            refresh_library=self._refresh_visible_library,
        )

    def _after_application_settings_saved(self) -> None:
        if self.project:
            self._schedule_autosave()

    def _refresh_visible_library(self) -> None:
        """Rescan only while the Hub is actually on screen; never navigates."""
        if getattr(self, "_project_view_state", "") == "hub":
            self._refresh_studio_empty_state()

    def _save_hub_preferences(self, root: str, auto_save: bool, interval: int, recent_count: int, cover: bool, restore_layout: bool, recovery_policy: str = "ask") -> None:
        # One writer for studio_preferences (2026-10-15): the shared helper
        # keeps keys this signature does not carry (reduce_motion,
        # startup_page). A later duplicate of this method used to win and
        # replaced the whole object. Like the settings dialog, rescan only
        # when the library root actually moved.
        from ..app.application_settings import save_hub_preferences

        previous_root = project_library_root()
        save_hub_preferences(root, auto_save, interval, recent_count, cover, restore_layout, recovery_policy)
        if self.project:
            self._schedule_autosave()
        if project_library_root() != previous_root:
            self._refresh_visible_library()

    @staticmethod
    def _choose_hub_project_root(editor: QLineEdit) -> None:
        chosen = QFileDialog.getExistingDirectory(editor.window(), tr('选择默认工程目录'), editor.text())
        if chosen:
            editor.setText(chosen)

    def _clear_recent_project_metadata(self) -> None:
        path = studio_settings_path()
        from ..storage.studio_settings import update_settings

        def mutate(payload):
            payload["recent_projects"] = []
            payload["recent_projects_cleared"] = True

        update_settings(path, mutate)
        self._refresh_studio_empty_state()

    def _set_library_manage_mode(self, enabled: bool) -> None:
        """Batch-selection mode: cards/list rows become checkable, clicks toggle."""
        enabled = bool(enabled)
        if enabled == bool(getattr(self, "_library_selection_mode", False)):
            return
        self._library_selection_mode = enabled
        if not enabled:
            self._library_selected_paths = set()
        button = getattr(self, "project_manage_button", None)
        if button is not None:
            button.blockSignals(True)
            button.setChecked(enabled)
            (bind_text(button, '完成') if enabled else bind_text(button, '管理'))
            button.blockSignals(False)
        bar = getattr(self, "project_manage_bar", None)
        if bar is not None:
            bar.setVisible(enabled)
        if hasattr(self, "studio_empty"):
            self._rebuild_project_library()

    def _library_item_clicked(self, target: str, checked: bool, source_widget=None) -> None:
        if getattr(self, "_library_selection_mode", False):
            self._set_library_item_selected(target, checked)
        else:
            self._open_recent_project_card(target, source_widget)

    def _set_library_item_selected(self, target: str, selected: bool) -> None:
        selected_paths = getattr(self, "_library_selected_paths", None)
        if selected_paths is None:
            selected_paths = self._library_selected_paths = set()
        key = str(Path(str(target)))
        if selected:
            selected_paths.add(key)
        else:
            selected_paths.discard(key)
        self._library_update_manage_bar()

    def _library_update_manage_bar(self) -> None:
        label = getattr(self, "project_manage_count_label", None)
        if label is None:
            return
        count = len(getattr(self, "_library_selected_paths", None) or ())
        bind_text(label, '已选 {count} 项', count=count)
        delete = getattr(self, "project_delete_button", None)
        if delete is not None:
            delete.setEnabled(count > 0)

    def _iter_library_item_widgets(self):
        for widget in list(getattr(self, "_hub_card_widgets", ()) or ()):
            yield widget
        for widget in list(getattr(self, "_hub_row_widgets", ()) or ()):
            yield widget

    @staticmethod
    def _library_record_is_empty(record: dict[str, object]) -> bool:
        """空工程 = 摘要已确认的前提下，无字幕且无可用源媒体。

        2026-09-18 III："尚未加载"不等于"空工程"——解析失败的回退记录没有
        _summary_loaded 标记，禁止被批量删除命中。
        """
        if not record.get("_summary_loaded"):
            return False
        count = int(record.get("cue_count", 0) or 0)
        if count:
            return False
        source_value = str(record.get("source_media") or "").strip()
        return (not source_value) or (not Path(source_value).is_file())

    def _library_select_empty_projects(self) -> None:
        self._library_select_displayed(
            predicate=lambda record: self._library_record_is_empty(record)
        )

    def _library_select_displayed(self, *, predicate=None, select_all: bool = False) -> None:
        records = list(getattr(self, "_hub_display_records", ()) or ())
        if select_all:
            targets = {str(record.get("path", "")) for record in records}
        elif predicate is not None:
            targets = {str(record.get("path", "")) for record in records if predicate(record)}
        else:
            targets = set()
        selected = getattr(self, "_library_selected_paths", None)
        if selected is None:
            selected = self._library_selected_paths = set()
        selected.clear()
        selected.update(targets)
        for widget in self._iter_library_item_widgets():
            path = getattr(widget, "_library_item_path", "")
            if path:
                widget.setChecked(path in selected)
        self._library_update_manage_bar()

    def _remove_recent_project_metadata_batch(self, targets: set[str]) -> None:
        if not targets:
            return
        def _normalized(path: str) -> str:
            return os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))

        wanted = {_normalized(target) for target in targets}
        settings = studio_settings_path()
        from ..storage.studio_settings import update_settings

        def mutate(payload):
            payload["recent_projects"] = [
                item for item in payload.get("recent_projects", [])
                if not isinstance(item, dict) or _normalized(item.get("path", "")) not in wanted
            ]

        update_settings(settings, mutate)
        # 2026-09-19：显式移除同步清持久化索引与内存 records——删除后的
        # 列表刷新不能再从索引渲染已删工程（离线盘的"保留记录"只适用于
        # 扫描时不可达，不适用于用户明确移除）。路径键统一 resolve+normcase
        # 后比较，避免原始/resolved 写法差异导致清不掉。
        from ..projects.studio_project import load_library_index, save_library_index

        with _LIBRARY_INDEX_LOCK:
            # Also prevent a scan captured before deletion from re-persisting
            # the old index after the card has been removed.
            self._hub_scan_generation = int(getattr(self, "_hub_scan_generation", 0)) + 1
            index = load_library_index()
            stale = [key for key in index if _normalized(key) in wanted]
            if stale:
                for key in stale:
                    index.pop(key, None)
                save_library_index(index)
        # 同步重算（索引命中时 <100ms），立即得到删除后的正确列表。
        try:
            self._hub_library_records = self._project_library_records()
        except (OSError, ValueError, TypeError):
            records = getattr(self, "_hub_library_records", None)
            if records:
                self._hub_library_records = [
                    record for record in records
                    if _normalized(str(record.get("path", ""))) not in wanted
                ]

    def _delete_selected_library_projects(self) -> None:
        selected = set(getattr(self, "_library_selected_paths", None) or ())
        if not selected:
            return
        records = {
            str(record.get("path", "")): record
            for record in (getattr(self, "_hub_display_records", ()) or ())
        }
        targets = [path for path in selected if path in records]
        if not targets:
            self._library_update_manage_bar()
            return
        preview = "\n".join(
            f"· {display_project_name(records[path])}" for path in targets[:6]
        )
        if len(targets) > 6:
            preview += '\n' + tr('… 以及另外 {count} 个', count=len(targets)-6)
        answer = studio_message_box(
            self,
            QMessageBox.Icon.Warning,
            tr('删除所选工程'),
            tr('确定删除 {value0} 个工程？\n\n{value1}\n\n仅移除工程文件（.2byteproj）与最近记录，源媒体和识别缓存不受影响。', value0=len(targets), value1=preview),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        deleted: list[str] = []
        failed: list[str] = []
        for path in targets:
            try:
                Path(path).unlink(missing_ok=True)
                deleted.append(path)
            except OSError:
                failed.append(path)
        self._remove_recent_project_metadata_batch(set(deleted))
        self._studio_trace(
            "LibraryBatchDelete",
            requested=len(targets),
            deleted=len(deleted),
            failed=len(failed),
        )
        self._library_selected_paths = set()
        self._refresh_studio_empty_state()
        self._library_update_manage_bar()
        if failed:
            studio_message_box(
                self,
                QMessageBox.Icon.Warning,
                tr('部分工程未能删除'),
                tr('{value0} 个工程文件删除失败（可能正被占用）：\n{value1}', value0=len(failed), value1='\n'.join((Path(path).name for path in failed[:5]))),
                QMessageBox.StandardButton.Ok,
                QMessageBox.StandardButton.Ok,
            )

    def _bind_recent_menu(self, button, target):
        from ..design.tool_menu import set_click_menu
        menu = create_studio_menu(button, theme_on_show=True)
        def prepare():
            if menu.actions():
                return
            actions = StudioHubMixin._recent_actions(menu)
            menu.triggered.connect(lambda chosen: StudioHubMixin._run_recent_action(self, target, chosen, actions))
        set_click_menu(button, menu, prepare)

    @staticmethod
    def _recent_actions(menu):
        details = menu.addAction("工程详情")
        rename = menu.addAction("重命名")
        menu.addSeparator()
        remove = menu.addAction("从最近记录移除")
        reveal = menu.addAction("打开所在目录")
        delete = menu.addAction("删除工程")
        return details, rename, remove, reveal, delete

    def _recent_project_menu(self, target: str) -> None:
        menu = create_studio_menu(self)
        actions = StudioHubMixin._recent_actions(menu)
        chosen = menu.exec(QCursor.pos())
        StudioHubMixin._run_recent_action(self, target, chosen, actions)

    def _run_recent_action(self, target, chosen, actions):
        details, rename, remove, reveal, delete = actions
        path = Path(target)
        if chosen is details:
            self._show_recent_project_details(str(path))
        elif chosen is rename and path.is_file():
            try:
                project = load_project(path)
            except (OSError, ValueError, TypeError):
                return
            value, accepted = QInputDialog.getText(
                self,
                tr('重命名工程'),
                tr('工程名称'),
                text=str((project.studio_state or {}).get("project_name") or path.stem),
            )
            if accepted and value.strip():
                project.studio_state = dict(project.studio_state or {})
                project.studio_state["project_name"] = value.strip()
                project.studio_state.pop("project_name_origin", None)
                project.studio_state.pop("project_name_automatic", None)
                from ..projects.project_disk import in_use, writing, SaveConflictError
                try:
                    with writing(path, project._studio_disk_version):
                        if in_use(path):
                            raise SaveConflictError(tr("此工程正在编辑，请先关闭工程再重命名。"))
                        save_project(project, path)
                except SaveConflictError as exc:
                    studio_message_box(self, QMessageBox.Icon.Warning, tr("重命名工程"), str(exc))
                self._refresh_studio_empty_state()
        elif chosen is remove:
            self._remove_recent_project_metadata(str(path))
            self._refresh_studio_empty_state()
        elif chosen is reveal and path.exists():
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
        elif chosen is delete:
            answer = studio_message_box(
                self, QMessageBox.Icon.Warning, tr('删除工程'), tr('确定删除 {value0}？', value0=path.name),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Yes:
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    studio_message_box(self, QMessageBox.Icon.Warning, tr('工程删除失败'), str(exc))
                    return
                self._remove_recent_project_metadata(str(path))
                self._refresh_studio_empty_state()
