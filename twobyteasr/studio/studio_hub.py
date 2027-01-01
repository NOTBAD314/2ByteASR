"""Project Hub presentation and preferences behavior for Subtitle Studio."""

from __future__ import annotations

from ..system import studio_mode

import json
import os
import queue
import re
import threading

from ..projects.studio_project import _LIBRARY_INDEX_LOCK
from ..i18n import tr, user_text, current_language, join_text
from ..projects.project_display_name import display_project_name, name_needs_read

from time import perf_counter
from pathlib import Path

import qtawesome as qta
from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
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

from .background_job import BackgroundJob
from .studio_helpers import _library_duration
from ..projects.studio_project import (
    _LIBRARY_INDEX_SUMMARY_KEYS,
    library_index_entry_stale,
    library_project_snapshot,
    load_library_index,
    load_project,
    project_library_root,
    require_private_output,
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

# Decoded library covers are cached by bytes, not count: a card view and a
# list view of ~120 projects need two sizes each, which thrashed a 128-entry
# cache on every view switch (2026-10-12).
from ..projects.project_paths import FilePresence, _INTERNAL_PROJECT_DIRS, _internal_project_snapshot, library_roots

_COVER_CACHE_BYTES = 64 * 1024 * 1024
_COVER_CACHE_ENTRIES = 600
_HERO_COVER_MAX_WIDTH = 1280


def _allowed_library_path(path: Path) -> bool:
    try:
        require_private_output(path)
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def _listed_by_name(path: Path) -> bool:
    """The same boundary without asking a disk, for lists the GUI thread draws. Whatever touches a file asks above."""
    from ..projects.before_upgrade import is_kept_name
    return not is_kept_name(path.name) and (
        not studio_mode.isolated() or path.is_relative_to(os.environ.get("TWOBYTE_UNIFIED_HOME", "")))


def _guard_library_action(owner, targets) -> bool:
    if studio_mode.isolated():
        if not all(path.suffix.lower() == ".2byteproj" and _allowed_library_path(path) for path in targets):
            studio_message_box(owner, QMessageBox.Icon.Warning, tr("隔离试用"),
                               tr("只能改名或删除试用目录中的工程副本。本次未更改任何文件。"))
            return False
    return True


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
        if studio_mode.daily() and record.get('path'):
            # A preserved legacy file and its working copy can share an ID.
            key = 'path:' + os.path.normcase(str(record['path']))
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


class StudioHubMixin:
    def _initialize_library_state(self):
        self._hub_ui_ready = False
        self._hub_rebuilding = False
        self._hub_layout_refreshing = False
        self._hub_render_signature = None
        self._hub_library_records = None
        self._hub_display_records = []
        self._hub_card_widgets = []     # the cards 兔白 may sit on: the two of the details (hub_shelf_page)
        self._library_cover_labels = {}
        self._hub_scan_generation = 0
        self._hub_scan_pending = False
        self._hub_scan_active_generation = None
        self._library_load_state = 'loading'
        self._library_error = ''
        self._library_presence_generation = 0
        self._library_presence_cancel = threading.Event()
        self._library_presence_thread = None
        self._hub_scan_report = None
        self._shelf_filter = 'all'
        self._shelf_all_records = []

    def _retire_library_work(self):
        self._hub_ui_ready = False
        self._hub_scan_generation += 1
        self._hub_scan_pending = False
        self._library_presence_generation += 1
        self._library_presence_cancel.set()
        for name in ('_hub_scan_timer', '_library_presence_timer'):
            timer = getattr(self, name, None)
            if timer is not None:timer.stop()
        self._library_cover_labels.clear()
        for name in ('_hub_name_job', '_library_cover_job'):
            job = getattr(self, name, None)
            if job is not None:job.cancel()

    def _library_trace(self, event, **fields):
        from ..diagnostics.event_log import emit
        emit('studio.library', component='studio_hub', result=event,
             generation=self._hub_scan_generation, **fields)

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

        def scan(_cancelled, report):
            self._hub_scan_report = report
            try:
                records = self._project_library_records()
            except Exception as exc:
                import traceback
                self._library_trace('scan_failed', error=str(exc), traceback=traceback.format_exc())
                records = {'error': f'工程库读取失败：{exc}。原工程未被修改。'}
            self._library_trace('scan_finished', count=len(records) if isinstance(records,list) else None,
                                duration_ms=round((perf_counter()-now)*1000,3))
            return records

        def over(kind, records):
            if kind == 'done':
                self.library_records_ready_signal.emit(records, scan_generation)

        # 2026-12-29: the library's threads (scan, presence, names, covers) call nothing of the page. They used
        # to send its signals; when the page was deleted during that call, the whole program crashed. Now they
        # leave what they found with a BackgroundJob, and the GUI thread sends the signals.
        self._hub_scan_job = BackgroundJob(
            self, scan, over, on_progress=lambda found: self.library_records_ready_signal.emit(*found),
            name="studio-library-scan", at_once=True)

    def _offer_library_names(self, records, scan_generation: int) -> None:
        """The names alone, before the files are read: on the scan's thread, or on the GUI thread."""
        found = ({'partial': records}, scan_generation)
        if threading.current_thread() is threading.main_thread():
            self.library_records_ready_signal.emit(*found)
        elif self._hub_scan_report is not None:
            self._hub_scan_report(found)

    @staticmethod
    def _check_library_presence(records, present=None) -> dict[str, tuple[bool, bool | None]]:
        """(project file present, source media present or None) per record path."""
        presence: dict[str, tuple[bool, bool | None]] = {}
        present = present or FilePresence()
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
                project_present = present(Path(path))
            except OSError:
                project_present = False
            try:
                media_present = present(Path(media)) if media else None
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
        shelf = getattr(self, 'project_shelf', None)
        if shelf is not None:shelf.setVisible(bool(display))     # the message takes the shelf's place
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
            self.library_presence_ready_signal.connect(self._library_presence_ready)
            self._library_presence_connected = True
        started = perf_counter()
        check = self._check_library_presence

        def probe(cancelled, _report):
            values = {}
            # Only the built-in checker uses a shared offline-drive cache.
            options = (FilePresence(),) if check is StudioHubMixin._check_library_presence else ()
            for row in records:
                if cancel.is_set() or cancelled():
                    return None
                values.update(check([row], *options))
            return values

        def over(kind, values):
            if kind == 'done' and values is not None:
                self.library_presence_ready_signal.emit(values, token)

        job = self._library_presence_job = BackgroundJob(self, probe, over,
            name='studio-library-presence', at_once=True)
        self._library_presence_thread = job.thread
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
                duration_ms=round((perf_counter()-started)*1000,3))

    def _rebuild_project_library_contents(self) -> None:
        """Put the library's records on the shelf: order them, count them for the left column, keep the
        ones the chosen filter and the search show.

        2026-12-20: the shelf is a list whose items are painted (``hub_shelf``). Setting its records is
        all a refresh costs, so there is no signature to compare, no card to keep or rebuild and nothing
        built while the user scrolls.
        """
        if not hasattr(self, "studio_empty"):
            return
        self.studio_empty.setVisible(self.project is None)
        if self.project is not None:
            return
        from .hub_shelf import shelf_matches, shelf_summary
        records = getattr(self, "_hub_library_records", None)
        records = list(self._recent_records_unchecked() if records is None else records)
        sort_mode = str(self.project_sort.currentData() or "recent") if hasattr(self, "project_sort") else "recent"
        if sort_mode == "name":
            records.sort(key=lambda record: str(display_project_name(record, read=False)).casefold())
        elif sort_mode == "created":
            records.sort(key=lambda record: str(record.get("created_at", "")), reverse=True)
        else:
            records.sort(key=lambda record: (str(record.get("last_opened", "")), str(record.get("updated_at", ""))), reverse=True)
        self._shelf_all_records = records
        presence = getattr(self, "_library_presence", None) or {}
        side = getattr(self, "shelf_sidebar", None)
        # A tall window names more material groups down the left; the rest stay under 其他素材.
        summary = shelf_summary(records, presence, top=side.group_room() if side is not None else 4)
        if side is not None:
            self._shelf_filter = side.set_summary(summary, self._shelf_filter)
            self._shelf_show_root()
        chosen_filter = self._shelf_filter
        named = frozenset(key for key, _name, _count in summary["groups"])
        shown = [record for record in records if shelf_matches(record, chosen_filter, presence=presence, named=named)]
        query = self.project_search.text().strip().casefold() if hasattr(self, "project_search") else ""
        if query:
            shown = [record for record in shown if query in str(display_project_name(record, read=False)).casefold()
                     or query in Path(str(record.get("source_media", ""))).name.casefold()]
        self._hub_rebuild_pending = False
        self._hub_display_records = shown
        view = getattr(self, "project_shelf", None)
        if view is None:
            return
        looking_at = (chosen_filter, query, sort_mode)
        same_question = looking_at == getattr(self, "_shelf_looking_at", None)
        self._shelf_looking_at = looking_at
        # Until the user picks a project the details show the first one (the most recent, as the old
        # banner did); a pick is kept while that project stays on the shelf.
        kept = view.choice() if getattr(self, "_shelf_picked", False) else ""
        bar = view.verticalScrollBar()
        place = bar.value()
        first = str(shown[0].get("path", "")) if shown else ""
        self._shelf_placing = True
        try:
            if view.shelf.set_records(shown):
                self._library_build_generation = getattr(self, "_library_build_generation", 0) + 1   # for the audits
                if not (kept and view.choose(kept)):
                    self._shelf_picked = False
                    view.choose(first)
                if same_question and place:
                    # The same shelf with a project more or less (a scan finished, one was deleted): stay put.
                    view.doItemsLayout()
                    bar.setValue(min(place, bar.maximum()))
                else:
                    view.scrollToTop()
            elif first and (not view.choice() or not kept):
                view.choose(first)
        finally:
            self._shelf_placing = False
        self._shelf_show_detail()
        self._start_library_cover_worker()
        self._library_update_manage_bar()

    def _shelf_show_root(self) -> None:
        """Where projects are kept, under the filters. Read once; again after the preferences were saved."""
        side = getattr(self, "shelf_sidebar", None)
        if side is None or getattr(self, "_shelf_root_shown", False):
            return
        self._shelf_root_shown = True
        try:
            side.set_path(str(project_library_root()))
        except OSError:
            side.set_path("")

    def _shelf_show_detail(self) -> None:
        view = getattr(self, "project_shelf", None)
        if view is None:
            return
        index = view.currentIndex()
        self._update_resume_project(view.shelf.record(index.row()) if index.isValid() else None)

    def _shelf_chosen(self, path: str) -> None:
        if path and not getattr(self, "_shelf_placing", False):
            self._shelf_picked = True       # the user's own pick (a click, the arrow keys, the details' list)
        self._shelf_show_detail()

    def _shelf_cover_wanted(self, record: dict[str, object], width: int, height: int, slot) -> None:
        self._enqueue_library_cover(record, width, height, slot)
        self._start_library_cover_worker()

    def _shelf_first_shown(self, record: dict[str, object]) -> None:
        """A project came on screen for the first time: read its exact name, repair what its record lacks."""
        path = str(record.get("path", "") or "")
        model = self.project_shelf.shelf

        def show_name(value: str, target: str = path) -> None:
            model.set_name(target, value)
            if target == getattr(self, "_resume_target", ""):
                self._shelf_show_detail()
        self._queue_display_name(record, model, show_name)
        known = getattr(self, "_shelf_auto_cover", None)
        now = perf_counter()
        if known is None or now - known[0] > 2.0:
            preferences = getattr(self, "_studio_preferences", None)
            known = self._shelf_auto_cover = (
                now, (preferences() if callable(preferences) else {}).get("auto_cover", True) is not False)
        self._queue_library_maintenance(record, known[1])

    def _shelf_open(self, path: str, from_detail: bool = False) -> None:
        """Open a project of the shelf; the opening starts from its picture (the card's, or the details')."""
        if not path:
            return
        view = self.project_shelf
        from ..design.transitions import visible_global_rect
        if from_detail:
            origin = visible_global_rect(self.resume_preview_image)
            image = getattr(self.resume_preview_image, "_project_cover", None)
        else:
            origin = view.cover_rect(path)
            key = view.shelf.cover_request(path)
            cached = getattr(self, "_library_cover_images", {}).get(key) if key else None
            image = cached[1] if cached is not None else None
        self._open_recent_project_card(path, origin=origin, cover_image=image)

    def _shelf_menu(self, path: str, _position=None) -> None:
        if path and not getattr(self, "_library_selection_mode", False):
            self._recent_project_menu(path)

    _SHELF_ACTIONS = ("details", "rename", "remove", "reveal", "delete")

    def _shelf_action(self, path: str, kind: str) -> None:
        """One of the project menu's actions, from a button of the details."""
        kinds = self._SHELF_ACTIONS
        if path and kind in kinds:
            StudioHubMixin._run_recent_action(self, path, kinds[kinds.index(kind)], kinds)

    def _shelf_room_changed(self) -> None:
        """The left column got taller or shorter: name as many material groups as fit now."""
        if getattr(self, "_hub_ui_ready", False) and self.project is None and not self._close_requested:
            self._refresh_studio_empty_state(rescan=False)

    def _set_shelf_filter(self, key: str) -> None:
        key = str(key or "all")
        if key == self._shelf_filter:
            return
        self._shelf_filter = key
        self._refresh_studio_empty_state(rescan=False)

    def _shelf_pick_empties(self) -> None:
        """兔白's note: show the empty projects and tick them, ready to be deleted or left."""
        self._shelf_filter = "empty"
        if getattr(self, "_library_selection_mode", False):
            self._refresh_studio_empty_state(rescan=False)
        else:
            self._set_library_manage_mode(True)
        self._library_select_empty_projects()

    def _shelf_show_project(self, path: str) -> None:
        """Choose a project by its path (from the details' list); bring it onto the shelf if a filter or
        the search hides it."""
        view = self.project_shelf
        if not view.choose(path, reveal=True):
            self._shelf_filter = "all"
            if self.project_search.text():
                self.project_search.blockSignals(True)
                self.project_search.clear()
                self.project_search.blockSignals(False)
            self._refresh_studio_empty_state(rescan=False)
            view.choose(path, reveal=True)

    def _shelf_other_covers(self) -> None:
        detail = getattr(self, "shelf_detail", None)
        if detail is None:
            return
        for row, record in detail.shown_others():
            if row.picture is None:
                self._enqueue_library_cover(record, row.COVER.width(), row.COVER.height(), row)
        self._start_library_cover_worker()

    def _queue_display_name(self, record: dict[str, object], widget, show) -> None:
        """Read a built card's exact name off the GUI thread, then ``show`` it.

        2026-10-22: the name needs a few fields of the project file, and the
        library parsed each whole file (up to tens of MB) on the GUI thread.
        Until it is read the card shows the library index's name."""
        path = str(record.get("path", "") or "")
        if record.get("summary_version") or record.get("_summary_loaded"):
            return
        if not path:
            return
        waiting = self.__dict__.setdefault("_hub_name_waiting", {})
        entries = waiting.setdefault(path, [])
        entries.append((widget, show))
        if len(entries) > 1:
            return  # already queued; the result updates every widget for it
        self.__dict__.setdefault("_hub_name_queue", queue.SimpleQueue()).put((path, dict(record)))
        self._start_name_reader()

    def _start_name_reader(self) -> None:
        """Read the names that wait; one thread at a time, which ends when none is left."""
        if self.__dict__.get("_hub_name_job") is not None:
            return
        work = self._hub_name_queue

        def read_names(cancelled, report):
            while not cancelled():
                try:
                    path, record = work.get_nowait()
                except queue.Empty:
                    return
                try:
                    value = display_project_name(record) if name_needs_read(record) else None
                except Exception:  # noqa: BLE001 - keep the provisional name
                    value = None
                report((path, value if value is not None else ""))

        def over(kind, _value):
            self._hub_name_job = None
            if kind != 'cancelled' and not work.empty():
                self._start_name_reader()       # queued while the thread was ending

        self._hub_name_job = BackgroundJob(
            self, read_names, over, on_progress=lambda found: self._display_name_ready(*found),
            name="library-names", at_once=True)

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
        """Show what the background check found: the tags on the cards, the count of empty projects and
        the details. Nothing is rebuilt; the shelf paints again."""
        view = getattr(self, "project_shelf", None)
        if view is None:
            return
        if self.project is None and self._hub_on_screen():
            self._rebuild_project_library()     # the 空工程 count and filter depend on which sources are gone
        view.shelf.refresh()
        self._shelf_show_detail()
        if self._hub_on_screen():
            preferences = getattr(self, "_studio_preferences", None)
            auto_cover = (preferences() if callable(preferences) else {}).get("auto_cover", True) is not False
            for record in getattr(self, "_hub_display_records", None) or []:
                self._queue_library_maintenance(record, auto_cover)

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
        self._start_library_cover_worker()
        key=getattr(self.resume_preview_image, '_library_cover_request', None)
        cached=getattr(self, '_library_cover_images', {}).get(key) if key else None
        expected = (record.get('cover_mtime_ns'), record.get('cover_size'))
        if cached is not None and (expected[0] is None or cached[0] == expected):
            return QPixmap.fromImage(cached[1])
        return QPixmap()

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
        wanted = getattr(self, "_library_cover_queue", None)
        if wanted is None:
            wanted = self._library_cover_queue = queue.Queue()
            self._library_cover_queued = set()
        if key not in self._library_cover_queued and wanted.qsize() < 400:
            self._library_cover_queued.add(key)
            wanted.put(key)

    def _start_library_cover_worker(self) -> None:
        """Read the covers that wait; one thread at a time, which ends when none is left."""
        if getattr(self, "_library_cover_job", None) is not None or getattr(self, "_close_requested", False):
            return
        wanted = getattr(self, "_library_cover_queue", None)
        if wanted is None or wanted.empty() or not hasattr(self, "library_cover_ready_signal"):
            return
        if not getattr(self, "_library_cover_connected", False):
            self.library_cover_ready_signal.connect(self._on_library_cover_ready)
            self._library_cover_connected = True

        def worker(cancelled, report):
            from PySide6.QtGui import QImage, Qt as _Qt
            while not cancelled():
                try:
                    key = wanted.get_nowait()
                except queue.Empty:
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
                            wanted.put(key)
                            continue
                        image.setText('source_stamp', stamp)
                    report((path, width, height, image))
                except OSError:
                    report((path, width, height, QImage()))

        def over(_kind, _value):
            self._library_cover_job = None
            self._start_library_cover_worker()      # asked for while the thread was ending

        self._library_cover_job = BackgroundJob(
            self, worker, over, on_progress=lambda found: self.library_cover_ready_signal.emit(*found),
            name="studio-library-covers", at_once=True)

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
            # A newer request already names different bytes for the same
            # cover. Do not let a later card inherit this stale first reply.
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

    def _set_library_cover(self, label, image):
        pixmap=QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(getattr(label, '_library_cover_dpr', 1.0))
        label._project_cover=image
        if label is getattr(self, 'resume_preview_image', None):
            self._resume_has_cover=True
            label.set_cover(pixmap)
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

    def _update_resume_project(self, record: dict[str, object] | None) -> None:
        """Show ``record`` in the details on the right (before 2026-12-20: the 「最近编辑」 banner)."""
        detail = getattr(self, "shelf_detail", None)
        if detail is None:
            return
        from .hub_shelf import edited_at, group_key, material_name
        view = self.project_shelf
        if not record:
            self.resume_preview_image._library_cover_request = None
            self._resume_has_cover = False
            self._resume_target = ""
            detail.show_project("", tr("还没有工程"), "", [
                ("0", tr("条字幕"), "quiet"), ("—", tr("时长"), "quiet"),
                ("—", tr("上次编辑"), "quiet"), (tr("没有"), tr("素材"), "quiet")], enabled=False)
            self.resume_preview_image.set_cover(self._shelf_blank_cover(False))
            detail.show_others("", {}, [], 0, "")
            return
        path = str(record.get("path", ""))
        source = str(record.get("source_media") or "")
        count = int(record.get("cue_count", 0) or 0)
        duration = max(0, int(record.get("duration_ms", 0) or 0))
        status_text, status_key = self._project_status(record)
        if status_key == "missing":
            state = (tr("读取失败") if str(record.get("status", "")).startswith("读取失败") else tr("已移动"), tr("工程文件"), "bad")
        elif status_key == "offline":
            state = (tr("离线"), tr("素材"), "warn")
        elif status_key == "checking":
            state = (tr("检查中…"), tr("素材"), "quiet")
        elif not source.strip():
            state = (tr("没有"), tr("素材"), "quiet")
        else:
            state = (tr("在位"), tr("素材"), "ok")
        self._resume_target = path
        detail.show_project(path, view.shelf.name(record), source, [
            (str(count), tr("条字幕"), "text" if count else "quiet"),
            (_library_duration(duration) if duration else "—", tr("时长"), "num" if duration else "quiet"),
            (self._library_edited_time(record) or "—", tr("上次编辑"), "num"),
            state], enabled=bool(path))
        detail.setToolTip("")
        cover = self._hero_cover_pixmap(record)
        self._resume_has_cover = not cover.isNull()
        self.resume_preview_image.set_cover(cover if not cover.isNull()
                                            else self._shelf_blank_cover(bool(str(record.get("cover_path") or ""))))
        everything = [item for item in (getattr(self, "_shelf_all_records", None) or ()) if str(item.get("path", "")) != path]
        key = group_key(record)
        others = [item for item in everything if group_key(item) == key] if key != "none" else []
        if others:
            title, arguments, group_filter, total = "「{name}」的其他工程", {"name": material_name(source)}, key, len(others)
        else:
            others, title, arguments, group_filter, total = everything, "最近编辑的其他工程", {}, "", 0
        floor = edited_at({"updated_at": "2000-01-01T00:00:00+00:00"})
        others = sorted(others, key=lambda item: edited_at(item) or floor, reverse=True)[:len(detail.same_rows)]
        detail.show_others(title, arguments, [
            (str(item.get("path", "")), view.shelf.name(item), int(item.get("cue_count", 0) or 0),
             self._library_edited_time(item), item) for item in others], total, group_filter)

    def _shelf_blank_cover(self, loading: bool) -> QPixmap:
        """The details' picture while there is none: the dark ground alone while one is being read, with a
        film sign when the project has no picture."""
        from ..design.tray_colours import tray_colours
        colours = tray_colours()
        key = (colours.picture, colours.well, bool(loading))
        cached = getattr(self, "_shelf_blank", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        pixmap = QPixmap(640, 360)
        pixmap.fill(QColor(colours.picture if loading else colours.well))
        if not loading:
            from ..design.themed_icons import colored_icon
            painter = QPainter(pixmap)
            painter.setOpacity(.5)
            colored_icon("fa5s.film", colours.ink_mute).paint(painter, QRect(288, 148, 64, 64))
            painter.end()
        self._shelf_blank = (key, pixmap)
        return pixmap

    def _set_project_library_view(self, mode: str, *, refresh: bool = True) -> None:
        mode = "list" if str(mode) == "list" else "card"
        self._project_library_view_mode = mode
        view = getattr(self, "project_shelf", None)
        if view is not None:
            view.set_mode(mode)
        if hasattr(self, "project_card_view_button"):
            self.project_card_view_button.setChecked(mode == "card")
        if hasattr(self, "project_list_view_button"):
            self.project_list_view_button.setChecked(mode == "list")

    def _show_recent_project_details(self, target: str) -> None:
        path = Path(str(target)).expanduser()
        scanned = getattr(self, "_hub_library_records", None)       # no file is read on the GUI thread
        records = [item for item in (scanned or self._project_library_records()) if str(item.get("path", "")) == str(path)]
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

        recent = [row for row in self.recent_project_records()
                  if _listed_by_name(Path(str(row.get("path", ""))))]
        if studio_mode.isolated():
            recent = [row for row in recent if _allowed_library_path(Path(str(row.get("path", ""))))]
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
                dirs[:] = [d for d in dirs if d.casefold() not in _INTERNAL_PROJECT_DIRS
                           and _allowed_library_path(Path(folder)/d)]
                for name in names:
                    path = Path(folder) / name
                    if (name.lower().endswith('.2byteproj') and str(path) not in provisional_seen
                            and _listed_by_name(path) and _allowed_library_path(path)):
                        provisional.append({'path': str(path), 'name': path.stem, '_summary_pending': True})
            if provisional:
                try:self._offer_library_names(provisional, scan_generation)
                except (AttributeError, RuntimeError):pass

        for recent_index, item in enumerate(recent):
            path = str(item.get("path", ""))
            project_path = Path(path).expanduser() if path else None
            # recent_project_records() found it gone: its drive is not asked again and again.
            gone = item.get("status") == "工程文件已移动"
            if project_path is not None and (_internal_project_snapshot(project_path, library_root) if gone
                                             else internal_snapshot(project_path)):
                continue
            resolved = str(project_path.resolve()) if project_path and not gone and project_path.exists() else path
            if path and resolved not in seen:
                record = dict(item)
                record["path"] = resolved
                if not gone and project_path.is_file():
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
            def walk_library():
                for folder, dirs, names in os.walk(library_root, onerror=walk_error):
                    if studio_mode.isolated():
                        dirs[:] = [d for d in dirs if _allowed_library_path(Path(folder)/d)]
                    for name in names:
                        if (name.lower().endswith('.2byteproj') and _listed_by_name(Path(folder)/name)
                                and _allowed_library_path(Path(folder)/name)):
                            yield Path(folder)/name
            candidates = sorted(
                walk_library(),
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
        roots = library_roots(project_library_root())
        root_keys = tuple(os.path.normcase(str(root)).rstrip("\\/") + os.sep for root in roots)

        def internal_snapshot(path: Path) -> bool:
            return any(_internal_project_snapshot(path, root) for root in roots)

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
            if internal_snapshot(Path(resolved)) or resolved in seen:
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
             and os.path.normcase(key).startswith(root_keys)
             and _listed_by_name(Path(key))
             and not internal_snapshot(Path(key))),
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
            if not _listed_by_name(path):
                continue
            record.setdefault("name", path.stem)
            record.setdefault("source_media", "")
            record.setdefault("modified", "")
            record.setdefault("cue_count", 0)
            record.setdefault("cover_path", "")
            record.setdefault("pinned", False)
            records.append(record)
        return records

    def _open_recent_project_card(self, target: str, source_widget=None, *, origin=None, cover_image=None, on_ready=None) -> None:
        """Card-level entry point; keeps the canonical path and reports progress.

        The opening starts from the project's own picture. The shelf gives where its card's picture is
        (``origin``, a global rectangle) and the picture; without them it is the one in the details."""
        from ..design.transitions import visible_global_rect
        if origin is None:
            cover = (source_widget.findChild(QLabel, 'projectCardCover') if source_widget is not None
                     else getattr(self, 'resume_preview_image', None))
            origin = visible_global_rect(cover) if cover is not None else QRect()
            if origin.isEmpty():
                origin = visible_global_rect(source_widget) if source_widget is not None else None
            cover_image = getattr(cover, '_project_cover', None)
        elif origin.isEmpty():
            origin = None
        loading = getattr(self.window(), '_studio_loading_session', None)
        if loading is not None:
            loading.view.clicked_cover = str(target), cover_image
        project_path = Path(str(target)).expanduser()
        self._studio_trace("RECENT_CLICK", card_id=str(project_path.stem), project_path=str(project_path))
        self._studio_trace("OPEN_REQUEST", project_path=str(project_path))
        exists = project_path.is_file()
        self._studio_trace("OPEN_VALIDATE", exists=exists)
        if not exists:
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
        request = {"on_ready": on_ready} if on_ready is not None else {}
        if host is not self and hasattr(host, "open_studio_project"):
            host.open_studio_project(str(project_path), mode="edit", source="recent_card", motion_origin=origin, **request)
        else:
            bind_text(self.hub_loading_label, '正在打开工程…')
            self.hub_loading_label.show()
            self.hub_loading_label.repaint()
            self.open_project(project_path, **request)

    def _remove_recent_project_metadata(self, target: str) -> None:
        self._remove_recent_project_metadata_batch({str(target)})

    def _set_hub_toolbar_mode(self, hub: bool) -> None:
        """Keep project-only actions out of the project-free Hub header."""
        for _step in self._hub_toolbar_steps(hub):
            pass

    def _hub_toolbar_steps(self, hub: bool):
        """The same in parts; behind the loading cover the event loop may turn between them."""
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
        yield
        video = getattr(self, "video", None)
        if video is not None:
            video.set_navigation_visible(not hub and self.isVisible())
        if hub and hasattr(self, "teach_banner"):
            self.teach_banner.hide()
        if hasattr(self, 'teach_banner'):          # the strip of 新手教学, for a film the user does that way
            from ..app.film_guide import project_shown
            project_shown(self)
        yield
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
            (getattr(self, "studio_versions_button", None), "fa5s.history"),
        ):
            if button is not None and button.property("hubIconRole") != theme_key()+":"+icon_role:
                install_themed_icon(button, icon_name, icon_role)
                button.setProperty("hubIconRole", theme_key()+":"+icon_role)
        yield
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
        yield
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
        from ..projects.studio_project import forget_outside_index_entries
        # A scan that began before this must not write the old entries back.
        self._hub_scan_generation = int(getattr(self, "_hub_scan_generation", 0)) + 1
        forget_outside_index_entries()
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
            self._library_update_manage_bar()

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
        view = getattr(self, "project_shelf", None)
        if view is not None:
            # The shelf paints the ticks from this set; it is replaced, not only changed, in places.
            picked = getattr(self, "_library_selected_paths", None)
            if picked is None:
                picked = self._library_selected_paths = set()
            view.set_picked(picked, bool(getattr(self, "_library_selection_mode", False)))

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
        # 立即从内存列表拿掉；不在界面线程重扫（清单里可能有很多离线路径），
        # 之后的后台扫描再核对。仍在工程库文件夹里的工程照旧列出。
        library = tuple(_normalized(root).rstrip("\\/") + os.sep for root in library_roots(project_library_root()))
        records = getattr(self, "_hub_library_records", None)
        if records:
            self._hub_library_records = [
                record for record in records
                if (key := _normalized(str(record.get("path", "")))) not in wanted
                or (key.startswith(library) and os.path.isfile(str(record.get("path", ""))))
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
        if not _guard_library_action(self, map(Path, targets)):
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
                require_private_output(Path(path)).unlink(missing_ok=True)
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
        from .library_resume import enabled
        resume = menu.addAction(tr("继续剪辑"))
        start = menu.addAction(tr("从头打开"))
        menu.addSeparator()
        details = menu.addAction("工程详情")
        dependencies = menu.addAction("工程依赖、归档与重新链接…")
        rename = menu.addAction("重命名")
        menu.addSeparator()
        remove = menu.addAction("从最近记录移除")
        reveal = menu.addAction("打开所在目录")
        delete = menu.addAction("删除工程")
        menu.addSeparator()
        forget = menu.addAction(tr("忘记此工程的续剪位置"))
        record = menu.addAction(tr("记录续剪位置"))
        record.setCheckable(True)
        record.setChecked(enabled())
        return details, rename, remove, reveal, delete, dependencies, resume, start, forget, record

    def _recent_project_menu(self, target: str) -> None:
        menu = create_studio_menu(self)
        actions = StudioHubMixin._recent_actions(menu)
        chosen = menu.exec(QCursor.pos())
        StudioHubMixin._run_recent_action(self, target, chosen, actions)

    def _run_recent_action(self, target, chosen, actions):
        details, rename, remove, reveal, delete = actions[:5]
        if len(actions) >= 10 and chosen is not None:
            from .library_resume import LibraryView, notice, update
            if chosen is actions[6] or chosen is actions[7]:
                self._open_recent_project_card(target, on_ready=LibraryView(self, target, chosen is actions[7]))
                return
            if chosen is actions[8] or chosen is actions[9]:
                try:
                    if chosen is actions[8]:
                        update(forget=target)
                        notice(self, "已忘记本机续剪位置，工程保存的位置不变。")
                    else:
                        update(recording=chosen.isChecked())
                except (ValueError, OSError):
                    notice(self, "未能更新本机续剪记录。")
                return
        if len(actions) > 5 and chosen is actions[5]:
            self.open_project(Path(target), on_ready=lambda: self.media_pool_panel._open_dependencies())
            return
        path = Path(target)
        if (chosen is rename or chosen is delete) and not _guard_library_action(self, (path,)):
            return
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
                from ..projects.project_disk import in_use, writing, SaveConflictError
                try:
                    with writing(path, project._studio_disk_version):
                        if in_use(path):
                            raise SaveConflictError(tr("此工程正在编辑，请先关闭工程再重命名。"))
                        if os.environ.get('TWOBYTE_UNIFIED_STUDIO')=='1':
                            from ..projects.durable_proposal import rename as rename_bound
                            rename_bound(project,path,value.strip())
                        else:
                            project.studio_state = dict(project.studio_state or {})
                            project.studio_state["project_name"] = value.strip()
                            project.studio_state.pop("project_name_origin", None)
                            project.studio_state.pop("project_name_automatic", None)
                            save_project(project,path)
                except (OSError, RuntimeError, ValueError) as exc:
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
                    require_private_output(path).unlink(missing_ok=True)
                except OSError as exc:
                    studio_message_box(self, QMessageBox.Icon.Warning, tr('工程删除失败'), str(exc))
                    return
                self._remove_recent_project_metadata(str(path))
                self._refresh_studio_empty_state()
