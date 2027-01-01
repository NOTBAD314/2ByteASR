"""Project lifecycle orchestration for Subtitle Studio."""

from __future__ import annotations

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import read_records_only, read_lookup

from ..diagnostics.studio_events import observed

import json
import os
import re
import shutil
import subprocess
import threading
import traceback
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from weakref import ref

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QFileDialog, QMessageBox, QToolTip

from ..i18n import current_language, translate, tr, user_text
from .project_display_name import display_project_name
from .project_paths import FilePresence
from ..caption_style.studio_fonts import missing_project_fonts
from ..system.processes import run_hidden_subprocess
from ..studio.studio_helpers import media_relink_warning, probe_media_identity
from ..media.media_availability import media_available
from .studio_project import (
    PROJECT_SUFFIX,
    ProjectValidationError,
    StudioMedia,
    SubtitleProject,
    film_length_in_doubt,
    hydrate_media_contract,
    load_project_to_edit as load_project,
    load_recovery_point,
    project_content_fingerprint,
    project_library_root,
    recovery_to_offer,
    save_project,
    studio_settings_path,
)
from ..subtitle_rules.studio_qc import terminology_from_project
from .studio_session import StudioSession
from ..design.studio_theme import apply_secondary_surface_theme, studio_message_box
from .project_dirty_guard import ProjectDirtyGuard, nested_navigation_pending
from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE

from ..i18n import bind_text


# 2026-11-19: an audio-only source (MP3/M4A recording) has no picture; ffmpeg
# then exits 0xFFFFFFEA ("Output file does not contain any stream"), and the
# library backfill retried it on every refresh. Known sources are skipped.
from .project_cover import (AUDIO_ONLY_SUFFIXES as _AUDIO_ONLY_SUFFIXES, NO_PICTURE_SOURCES as _NO_PICTURE_SOURCES,
                            media_has_no_picture as _media_has_no_picture, picture_key as _picture_key)

# One ordered writer for library-index updates made while a project opens.
from concurrent.futures import ThreadPoolExecutor
_LIBRARY_INDEX_WRITER = ThreadPoolExecutor(max_workers=1, thread_name_prefix='library-index-writer')


BLANK_NAME = "未命名工程"
_BLANK_FILE_LIMIT = 64 * 1024       # an empty project is a few KB; nothing larger is read to find out


def _blank_project(name: str) -> SubtitleProject:
    number = name[len(BLANK_NAME):].strip()
    project = SubtitleProject(media=StudioMedia(path="", display_name=name, duration_ms=0))
    project.studio_state["project_name_origin"] = {"kind": "unnamed", "number": int(number) if number else None}
    return project


def new_blank_project() -> Path:
    """Write the next 未命名工程 into the library: no media, no captions."""
    library = project_library_root()
    name = BLANK_NAME
    index = 2
    while (library / name / f"{name}{PROJECT_SUFFIX}").is_file():
        name = f"{BLANK_NAME} {index}"
        index += 1
    project_dir = library / name
    for child in ("source", "autosave", "cache", "preview", "backup", "exports"):
        (project_dir / child).mkdir(parents=True, exist_ok=True)
    return save_project(_blank_project(name), project_dir / f"{name}{PROJECT_SUFFIX}")


def _never_used(path: Path) -> bool:
    """The file still says what ``new_blank_project`` wrote, and no recovery copy says more."""
    try:
        if path.stat().st_size > _BLANK_FILE_LIMIT or any((path.parent / "autosave").iterdir()):
            return False
        from .studio_project import _isolated_recovery, _autosave_path_for_identity
        if _isolated_recovery():
            checkpoint = _autosave_path_for_identity("", path, None)
            if checkpoint.exists() or any(checkpoint.parent.glob(f"{checkpoint.stem}.*{PROJECT_SUFFIX}")):
                return False
        found, blank = (project.to_dict() for project in (load_project(path), _blank_project(path.stem)))
    except (OSError, ValueError, TypeError):
        return False
    for payload in (found, blank):
        for key in ("project_id", "created_at", "updated_at"):
            payload.pop(key, None)
        for segment in payload["edit_sequence"].get("segments", ()):
            segment.pop("id", None)     # drawn at random, like the project's own
    return found == blank


def unused_blank_project(records) -> Path | None:
    """A recent 未命名工程 that was opened and left empty: it is taken again instead of making one more."""
    library = project_library_root()
    for record in records:
        if not isinstance(record, dict) or record.get("cue_count") or record.get("source_media"):
            continue
        path = Path(str(record.get("path") or ""))
        if (re.fullmatch(rf"{BLANK_NAME}(?: \d+)?", path.stem) and path.parent.parent == library
                and _never_used(path)):
            return path
    return None


class _QueuedExportSave(QObject):
    """Brings the end of a queued export from the render queue's thread to the GUI thread.

    2026-12-29: one for the whole program, never deleted. It used to be a child of the page; when the
    page was deleted while that thread was sending the signal, the whole program crashed."""
    completed = Signal(object, object, int)
    _instance = None

    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        super().__init__()
        self.completed.connect(self.deliver, Qt.ConnectionType.QueuedConnection)

    @Slot(object, object, int)
    def deliver(self, page_ref, project_ref, generation):
        from shiboken6 import isValid
        page = page_ref()
        if page is not None and isValid(page):
            page.project_controller.save_after_video_export(project_ref(), generation)


def _clear_recovery_notice(page):
    notice = vars(page).pop('_recovery_notice', None)
    if notice is not None:
        notice.hide()
        page._studio_command_layout.removeWidget(notice)
        notice.deleteLater()


def _show_recovery_notice(page, path, *, label='⚠ 打开时已回退'):
    """Keep the fallback visible after player and save messages replace the status."""
    bar = getattr(page, '_studio_command_layout', None)
    if bar is None:
        return
    from PySide6.QtWidgets import QLabel
    _clear_recovery_notice(page)
    notice = QLabel(bar.parentWidget())
    notice.setTextFormat(Qt.TextFormat.PlainText)
    notice.setObjectName('studioFilename')  # Toolbar foreground follows the active theme.
    bind_text(notice, label)
    detail = f"{page.save_state.text()}\n{path}"
    origin = getattr(page, 'project_path', None)
    if origin:
        detail += f"\n{tr('打开时的工程')}\n{origin}"
    notice.setToolTip(detail)
    notice.setAccessibleDescription(detail)
    bar.insertWidget(bar.indexOf(page.save_state), notice)
    page._recovery_notice = notice
    notice.show()
    fit = getattr(page, '_fit_studio_toolbar', None)
    if fit is not None:
        fit(True)


def offer_caption_rescue(page, path, error):
    from PySide6.QtWidgets import QMessageBox
    from ..exports.subtitle_rescue_ui import SubtitleRescueDialog
    box = QMessageBox(QMessageBox.Icon.Warning, tr('素材路径不一致'), str(error), parent=page)
    box.setObjectName('captionPathMismatch')
    box.setInformativeText(tr('字幕救援会把原文和原时间保存在新目录的 input-copy.json 中。'))
    rescue = box.addButton(tr('建立字幕恢复副本…'), QMessageBox.ButtonRole.ActionRole)
    keep = box.addButton(tr('保留原稿并关闭'), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(keep)
    box.exec()
    if box.clickedButton() is rescue:
        page._subtitle_rescue_dialog = SubtitleRescueDialog(str(path))
        page._subtitle_rescue_dialog.show()


class StudioProjectController:
    """Coordinate project persistence and page population without owning UI state."""

    __slots__ = ("page", "session", "_sync_recovery_request")

    def __init__(self, page, session: StudioSession):
        self.page = page
        self.session = session
        self._sync_recovery_request = None
        from .project_disk import track_open
        track_open(getattr(session, 'project', None), getattr(session, 'project_path', None))

    @contextmanager
    def _studio_operation(
        self,
        name: str,
        *,
        project_id: str = "",
        media_path: str = "",
        blocking_ui_thread: bool = True,
    ):
        """Record a Studio-open operation with packaged-runtime timing fields."""
        with GLOBAL_STUDIO_TRACE.operation(
            name,
            project_id=project_id,
            media_path=media_path,
            blocking_ui_thread=blocking_ui_thread,
        ):
            yield

    @property
    def dirty_guard(self) -> ProjectDirtyGuard:
        return ProjectDirtyGuard(self.page)

    def _nested_navigation_blocked(self, path=None):
        working = vars(self.page).get('_nested_work_path')
        if working is None:
            return False
        if path is not None and self.session.project is None and Path(path).resolve() == working:
            return False
        bind_text(self.page.save_state, '请先完成嵌套编辑，再从主序列打开工程')
        return True

    def import_media_dialog(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self.page,
            tr('导入媒体'),
            "",
            "媒体文件 (*.mp4 *.mkv *.mov *.webm *.flv *.avi *.gif *.wav *.mp3 *.m4a *.flac *.aac);;所有文件 (*)",
        )
        if path:
            self.page._open_or_create_media_project(Path(path))

    @observed('project.create')
    def create_blank_project(self, *, focus_clip_assistant: bool = False, on_ready=None) -> None:
        """Open an empty Studio: no media, no cues, no XML."""
        if self._nested_navigation_blocked():
            return
        page = self.page
        if not self.dirty_guard.confirm("新建工程", on_saved=lambda: self.create_blank_project(focus_clip_assistant=focus_clip_assistant,on_ready=on_ready)):
            return
        target = new_blank_project()
        loading = getattr(page.window(), '_studio_loading_session', None)
        if loading is not None:
            loading.view.fresh_path = str(Path(target).resolve())
        page.open_project(target, skip_dirty_guard=True, on_ready=on_ready)
        if focus_clip_assistant and page.project is not None:
            page._open_clip_assistant()

    @observed('studio.leave')
    def show_project_hub(self, *, skip_dirty_guard: bool = False) -> bool:
        """Show the Studio entry surface without implicitly opening a project."""
        if self._nested_navigation_blocked():
            return False
        page = self.page
        from .studio_save import defer_navigation_until_saved
        if defer_navigation_until_saved(page, lambda: self.show_project_hub(skip_dirty_guard=skip_dirty_guard)):
            return False
        if (not skip_dirty_guard or nested_navigation_pending(page)) and not self.dirty_guard.confirm("关闭当前工程", on_saved=lambda: self.show_project_hub()):
            return False
        page._cancel_media_ingest()
        if hasattr(page, "_close_export_workspace"):
            page._close_export_workspace()
        page._project_view_state = "hub"
        page._project_opening_path = ""
        gate = getattr(page, '_readiness', None)
        if page.project is not None or (gate is not None and gate.active):
            page._close_project_session("project_hub")
        bind_text(page.filename, tr('2ByteASR  兔白字幕'))
        bind_text(page.save_state, translate('未打开项目', current_language()))
        page._recovered_autosave_pending = False
        page._review_mode = False
        page._review_playback = None
        page.review_summary_strip.hide()
        page.cue_model.set_project(None)
        page.timeline.set_project(None)
        if hasattr(page, "_widget_alive") and page._widget_alive(getattr(page, "position_overlay", None)):
            page.position_overlay.hide()
        elif hasattr(page, "position_overlay"):
            try:
                page.position_overlay.hide()
            except RuntimeError:
                pass
        page._set_hub_toolbar_mode(True)
        page.hub_loading_label.hide()
        page.studio_empty.show()
        page.studio_empty.raise_()
        page._refresh_studio_empty_state()
        return True

    def open_project_dialog(self) -> None:
        page = self.page
        if self._nested_navigation_blocked():
            return
        path, _selected = QFileDialog.getOpenFileName(
            page, tr('打开 Subtitle Project'), "", "2ByteASR Project (*.2byteproj)"
        )
        if path:
            host = page.window()
            if host is not page and hasattr(host, "open_studio_project"):
                host.open_studio_project(path, mode="edit", source="open_dialog")
            else:
                page.open_project(path)

    def most_recent_project(self, *, settings_path_fn=studio_settings_path) -> str:
        try:
            payload = json.loads(settings_path_fn().read_text(encoding="utf-8"))
            recent = payload.get("recent_projects", []) if isinstance(payload, dict) else []
        except (OSError, ValueError, TypeError):
            recent = []
        for item in recent:
            path = item.get("path", "") if isinstance(item, dict) else item
            if Path(str(path)).is_file():
                return str(path)
        return ""

    def recent_project_records(self, *, settings_path_fn=studio_settings_path) -> list[dict[str, object]]:
        try:
            payload = json.loads(settings_path_fn().read_text(encoding="utf-8"))
            recent = payload.get("recent_projects", []) if isinstance(payload, dict) else []
        except (OSError, ValueError, TypeError):
            recent = []
        # The GUI thread (command palette) uses what the last library check found: the list
        # holds every project outside the library, and an offline drive answers slowly.
        on_gui = threading.current_thread() is threading.main_thread()
        known = getattr(self.page, "_library_presence", None) or {}
        present = FilePresence()
        records: list[dict[str, object]] = []
        for item in recent:
            record = dict(item) if isinstance(item, dict) else {"path": str(item)}
            path = Path(str(record.get("path", "")))
            record.setdefault("name", path.stem)
            record.setdefault("source_media", "")
            record.setdefault("modified", "")
            record.setdefault("cue_count", 0)
            record.setdefault("cover_path", "")
            if not (known.get(str(path), (True,))[0] if on_gui else present(path)):
                record["status"] = "工程文件已移动"
            else:
                record.setdefault("status", "可打开")
            record.setdefault("pinned", False)
            records.append(record)
        return records

    def _remember_recent_project(self, path: Path, *, settings_path_fn=studio_settings_path,
                                 background_index: bool = False) -> None:
        if getattr(self.page, "working_copy", False):
            return          # a nest's editor (nested_sequence_ui): never listed as a project of the user's
        settings_path = settings_path_fn()
        from ..storage.studio_settings import update_settings

        def mutate(payload):
            resolved = str(path.resolve())
            existing = payload.get("recent_projects", []) if isinstance(payload, dict) else []
            previous = next(
                (
                    dict(item)
                    for item in existing
                    if isinstance(item, dict) and str(item.get("path", "")) == resolved
                ),
                {},
            )
            project = self.session.project
            existing_cover = previous.get("cover_path", "")
            from .project_cover import canonical_cover as cover_for
            canonical_cover = cover_for(path)
            cover_path = str(canonical_cover) if canonical_cover.is_file() else existing_cover
            current = {
                "path": resolved,
                "name": str(project.studio_state.get("project_name") or path.stem) if project else path.stem,
                "name_origin": dict(project.studio_state.get("project_name_origin") or {}) if project else {},
                "name_custom": bool(project and project.studio_state.get("project_name") and not project.studio_state.get("project_name_automatic")),
                "source_media": project.media.path if project else "",
                "modified": project.updated_at if project else "",
                "last_opened": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                "created_at": project.created_at if project else "",
                "updated_at": project.updated_at if project else "",
                "duration_ms": project.media.duration_ms if project else 0,
                "cue_count": len(read_records_only(project)) if project else 0,
                "cover_path": str(cover_path or ""),
                "status": "已保存",
                "pinned": bool(previous.get("pinned", False)),
            }
            if project is not None:
                from .project_summary import summary_from_payload
                summary=summary_from_payload(path,dict(project_id=project.project_id,
                    media=vars(project.media),studio_state=project.studio_state,
                    generation_metadata=project.generation_metadata,cues=len(read_records_only(project)),
                    created_at=project.created_at,updated_at=project.updated_at),current)
                # Preserve the existing settings contract; extra summary fields
                # belong only to the rebuildable library index.
                current.update({key:summary[key] for key in current if key in summary})
            retained = []
            for item in existing:
                item_path = item.get("path", "") if isinstance(item, dict) else item
                if str(item_path) != resolved:
                    retained.append(item)
            retained.sort(key=lambda item: not bool(item.get("pinned", False)) if isinstance(item, dict) else True)
            from .studio_project import trim_recent_projects
            payload["recent_projects"] = trim_recent_projects([current] + retained, 10)
            return current

        current = update_settings(settings_path, mutate, required=False)
        if current:
            self._touch_library_index_entry(path, current, background=background_index)

    def _touch_library_index_entry(self, path: Path, recent_record: dict, *, background: bool = False) -> None:
        """Keep the persisted Library index fresh for one project (save/open).

        2026-09-19：索引是工程库首屏的数据源；保存或打开工程时把摘要与
        (mtime_ns, size) 指纹一起写回，重启后首屏即可显示最新数据，
        后台扫描也无需再全量解析这个工程。
        """
        from .studio_project import load_library_index, save_library_index

        try:
            stat = path.resolve().stat()
        except OSError:
            return
        index = load_library_index()
        resolved = str(path.resolve())
        entry = {
            "mtime_ns": int(stat.st_mtime_ns),
            "size": int(stat.st_size),
            "needs_metadata_repair": False,
            "summary_version": 1,
            "name_origin": dict(recent_record.get("name_origin") or {}),
            "name_custom": bool(recent_record.get("name_custom")),
            "project_id": (self.session.project.project_id if self.session.project else ""),
            "name": str(recent_record.get("name") or path.stem),
            "cue_count": int(recent_record.get("cue_count") or 0),
            "duration_ms": int(recent_record.get("duration_ms") or 0),
            "source_media": str(recent_record.get("source_media") or ""),
            "created_at": str(recent_record.get("created_at") or ""),
            "updated_at": str(recent_record.get("updated_at") or ""),
            "width": int(self.session.project.media.width or 0) if self.session.project else 0,
            "height": int(self.session.project.media.height or 0) if self.session.project else 0,
            "cover_path": str(recent_record.get("cover_path") or ""),
        }
        if index.get(resolved) and int(index[resolved].get("mtime_ns", -1)) == entry["mtime_ns"]:
            previous = index[resolved]
            if self.session.project is None:
                for dimension in ("width", "height"):
                    entry[dimension] = int(previous.get(dimension) or 0)
            entry["project_id"] = entry["project_id"] or str(previous.get("project_id") or "")
        from .studio_project import _LIBRARY_INDEX_LOCK

        def write():
            with _LIBRARY_INDEX_LOCK:
                latest=load_library_index()
                latest[resolved]=entry
                save_library_index(latest)
        if background:
            _LIBRARY_INDEX_WRITER.submit(write)
        else:
            write()

    def _ensure_project_cover(self, project_path: Path, project: SubtitleProject, *, timeout: float = 20) -> Path | None:
        """Write ``preview/project-cover.jpg`` from the project's picture; None when there is none.

        Runs on a worker thread and touches no page state: ``self`` may be None.
        """
        from .project_cover import write_project_cover
        return write_project_cover(project_path, project, run=run_hidden_subprocess, timeout=timeout)

    def _relink_media(
        self,
        *,
        probe_media_identity_fn=probe_media_identity,
        message_box_fn=studio_message_box,
    ) -> None:
        page = self.page
        project = self.session.project
        if not project:
            return
        from .studio_project import _normalized_media_source
        path = _normalized_media_source(project.media.path)
        asset = next((a for a in project.media_pool if _normalized_media_source(a.canonical_source) == path), None)
        if asset is None:
            page.media_availability.show_media()
            return
        page.media_availability.choose_relink(asset.asset_id)

    @observed('media.replace')
    def _attach_media_to_current(
        self,
        media_path: Path,
        *,
        add_to_timeline: bool = False,
        target_track_id: str = "",
    ) -> None:
        project = self.session.project
        if project is not None:
            primary = not str(project.media.path or "").strip() and not project.media_pool
            self.page._begin_media_ingest(
                media_path,
                add_to_pool=not primary,
                add_to_timeline=bool(add_to_timeline and not primary),
                **({"target_track_id": target_track_id} if target_track_id else {}),
            )

    def _open_or_create_media_project(
        self,
        media_path: Path,
        *,
        project_library_root_fn=project_library_root,
        probe_media_identity_fn=probe_media_identity,
        save_project_fn=save_project,
        message_box_fn=studio_message_box,
    ) -> None:
        current = self.session.project
        if current is not None:
            self._attach_media_to_current(media_path)
            return
        project_dir = project_library_root_fn() / media_path.stem
        candidate = project_dir / f"{media_path.stem}{PROJECT_SUFFIX}"
        for child in ("source", "autosave", "cache", "preview", "backup", "exports"):
            (project_dir / child).mkdir(parents=True, exist_ok=True)
        legacy = Path.home() / "Desktop" / "2ByteASR Projects" / media_path.stem / f"{media_path.stem}{PROJECT_SUFFIX}"
        if not candidate.is_file() and legacy.is_file():
            answer = message_box_fn(
                self.page,
                QMessageBox.Icon.Question,
                "检测到旧版字幕工程",
                f"是否将旧工程复制到新的工程库？\n{project_library_root_fn()}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                shutil.copy2(legacy, candidate)
            else:
                candidate = legacy
        if candidate.is_file():
            self.page.open_project(candidate)
            return
        media = StudioMedia(path="", display_name=media_path.name)
        project = SubtitleProject(media=media)
        self.session.project_path = save_project_fn(project, candidate)
        self.page.open_project(self.session.project_path)
        self.page._begin_media_ingest(media_path)

    def open_project_entry(self,path: str | os.PathLike[str],*,single_shot_fn,skip_dirty_guard: bool=False,on_ready=None,expected_result_ref=None):
        """Single entry for opening a .2byteproj in Studio (home, completion page, hub, MCP).

        A visible window goes through StudioReadiness, which loads the project on
        a worker thread and starts mpv before showing it; offscreen runs and
        tests call ``open_project`` directly.  ``on_ready()`` runs once the
        project is open.  ``expected_result_ref`` is set when opening a fresh
        recognition result: the loaded project must be that committed result.
        """
        from PySide6.QtWidgets import QApplication
        page=self.page
        if self._nested_navigation_blocked(path):
            return
        if getattr(getattr(page, '_persistence_queue', None), 'busy', False):
            from .studio_save import defer_navigation_until_saved
            defer_navigation_until_saved(page, lambda: self.open_project_entry(
                path, single_shot_fn=single_shot_fn, skip_dirty_guard=skip_dirty_guard,
                on_ready=on_ready, expected_result_ref=expected_result_ref))
            return
        from .studio_save import cancel_navigation_after_save
        cancel_navigation_after_save(page)
        session = getattr(page.window(), '_studio_loading_session', None)
        explicit_load = session is not None and session.active
        asynchronous = explicit_load or (page.isVisible() and QApplication.platformName() != 'offscreen')
        # A second desktop request can refer to the very same name after another
        # editor saved it. The synchronous path has no StudioReadiness dirty gate.
        if (not asynchronous and not skip_dirty_guard and page.project is not None and self.session.project_path
                and Path(path).resolve() == Path(self.session.project_path).resolve()):
            from .unified_document import attached
            if attached(page.project) is not None and not self.dirty_guard.confirm(
                    "打开工程", on_saved=lambda: self.open_project_entry(
                        path, single_shot_fn=single_shot_fn, on_ready=on_ready,
                        expected_result_ref=expected_result_ref)):
                return
        if asynchronous:
            from ..studio.studio_readiness import StudioReadiness
            gate=getattr(page,'_readiness',None)
            if gate is None:gate=page._readiness=StudioReadiness(page)
            if expected_result_ref:
                def _after_verified_ready():
                    self._maybe_run_auto_pipeline(
                        self.session.project,
                        expected_result_ref=expected_result_ref,
                        refresh_ui=True,
                    )
                    if callable(on_ready):
                        on_ready()
                gate.on_ready=_after_verified_ready
            else:
                gate.on_ready=on_ready
            return gate.begin(path,skip_dirty_guard=skip_dirty_guard,expected_result_ref=expected_result_ref)
        result=self.open_project(path,single_shot_fn=single_shot_fn,skip_dirty_guard=skip_dirty_guard,
                                 expected_result_ref=expected_result_ref, library_view=getattr(on_ready, "library_view", None))
        loaded_path = self.session.project_path
        if (page.project is not None and page._project_view_state == 'open'
                and loaded_path is not None and Path(loaded_path).resolve() == Path(path).resolve()):
            if expected_result_ref:
                from ..recognition.recognition_result import verify_result_reference
                verify_result_reference(expected_result_ref, project=page.project, project_path=loaded_path)
                self._maybe_run_auto_pipeline(
                    self.session.project,
                    expected_result_ref=expected_result_ref,
                    refresh_ui=True,
                )
            if on_ready is not None:
                on_ready()
        return result

    def _maybe_run_auto_pipeline(self, project, *, expected_result_ref=None, refresh_ui: bool = False):
        """Run the scheme's 3-switch auto-pipeline once on newly delivered projects."""
        if project is None:
            return None
        page = self.page
        try:
            from ..studio.studio_finish_flow import run_scheme
            from .auto_pipeline import maybe_run_auto_pipeline
            from .unified_document import attached
            receipt = maybe_run_auto_pipeline(
                project,
                is_new_delivery=bool(expected_result_ref),
                run=None if attached(project) is None else
                lambda rec, config, store: run_scheme(page, rec, config=config, store=store),
            )
        except Exception as exc:  # noqa: BLE001
            if hasattr(page, "_studio_trace"):
                page._studio_trace("AUTO_PIPELINE_FAILED", exception_type=type(exc).__name__, message=str(exc))
            return None
        if receipt is None:
            return None
        if hasattr(page, "_studio_trace"):
            page._studio_trace(
                "AUTO_PIPELINE_APPLIED",
                series_id=receipt.series_id,
                auto_applied=receipt.auto_applied_count,
                remaining_review=receipt.remaining_review_count,
            )
        if refresh_ui:
            page._manual_text_baselines = {cue.id: cue.text for cue in read_records_only(project)}
            if hasattr(page, "cue_model"):
                page.cue_model.set_project(project)
            if hasattr(page, "timeline"):
                page.timeline.set_project(project)
            if hasattr(page, "_populate_speakers"):
                page._populate_speakers()
            page._qc_terminology = terminology_from_project(project)
            try:
                from ..studio.studio_finish_flow import refresh_finish_checklist
                refresh_finish_checklist(page)
            except Exception:  # noqa: BLE001
                pass
        return receipt

    @observed('project.open')
    def open_project(
        self, path: str | os.PathLike[str], *, single_shot_fn,
        skip_dirty_guard: bool = False,
        expected_result_ref=None, recovery=True, library_view=None,
    ) -> None:
        """``recovery=False``: the saved project itself, whatever recovery point there is."""
        from ..design.ui_motion import reveal_cue
        page = self.page
        # Contents already settle the visible splitters once. A second full
        # widget-tree pass here used to delay every project transition.
        result = self._open_project_contents(
            path, single_shot_fn=single_shot_fn, skip_dirty_guard=skip_dirty_guard,expected_result_ref=expected_result_ref,
            recovery=recovery, library_view=library_view,
        )
        if page.project is not None and page._project_view_state == "open":
            page._studio_trace("UI_READY", upper_sizes=page.upper_splitter.sizes(),
                               workspace_sizes=page.workspace_splitter.sizes())
            reveal_cue(page.studio_toolbar)
            from ..studio.studio_readiness import mcp_handoff_done
            mcp_handoff_done(page, path, committed=True)
        return result

    def _open_project_contents(self, path, *, single_shot_fn, skip_dirty_guard=False,expected_result_ref=None, recovery=True, library_view=None):
        # Synchronous compatibility API for non-visible tools/tests. User
        # navigation consumes these same steps through StudioReadiness.
        for _ in self._open_project_steps(path, single_shot_fn=single_shot_fn,
                                          skip_dirty_guard=skip_dirty_guard,expected_result_ref=expected_result_ref,
                                          recovery=recovery, library_view=library_view):
            pass

    def _open_project_steps(
        self,
        path: str | os.PathLike[str],
        *,
        single_shot_fn,
        skip_dirty_guard: bool = False,
        loaded_project=None,
        expected_result_ref=None,
        async_recovery=False,
        disk_reload=None,
        recovery=True, library_view=None,
    ) -> None:
        from ..design.gui_slices import GuiSlice, GUI_YIELD
        _gui_slice = GuiSlice()
        page = self.page
        if self._nested_navigation_blocked(path):
            return
        from .studio_save import defer_navigation_until_saved
        if disk_reload and getattr(getattr(page, '_persistence_queue', None), 'busy', False):
            raise RuntimeError(tr('工程仍在保存，请稍后重新加载'))
        if defer_navigation_until_saved(page, lambda: self.open_project(
                path, single_shot_fn=single_shot_fn, skip_dirty_guard=skip_dirty_guard,
                expected_result_ref=expected_result_ref)):
            return
        for name in ('_highlight_source_view', '_highlight_range_editor'):
            dialog = getattr(page, name, None)
            if dialog is not None:
                dialog.close()
        from ..studio.studio_source_monitor import close_source_monitor
        close_source_monitor(page)
        page._highlight_preview = None
        page.timeline._highlight_preview_range = None
        page.timeline._highlight_key_moment = None
        profile_started = perf_counter()
        profile_mark = profile_started
        profile: dict[str, float] = {}
        open_stage = "REQUEST"
        requested_path = Path(path).expanduser()
        previous_view_state = page._project_view_state
        current_path = self.session.project_path
        replacing = self.session.project is not None and (
            current_path is None
            or requested_path.resolve() != Path(current_path).resolve()
        )
        if (replacing and not skip_dirty_guard or nested_navigation_pending(page)) and not self.dirty_guard.confirm("打开其它工程", on_saved=lambda: self.open_project(
                path, single_shot_fn=single_shot_fn, expected_result_ref=expected_result_ref)):
            return
        page._cancel_media_ingest()
        page._studio_trace("OPEN_REQUEST", project_path=str(requested_path))
        if hasattr(page, "_close_export_workspace"):
            page._close_export_workspace()
        page._project_view_state = "loading"
        page._project_opening_path = str(requested_path.resolve())
        project_id = page._project_opening_path
        if hasattr(page, "_studio_startup_begin"):
            page._studio_startup_begin(project_id=project_id)
            page._studio_mark_startup_milestone("PROJECT_LOAD_START", project_path=str(requested_path))
        page._studio_trace("VIEW_TRANSITION", source="hub", target="loading")
        try:
            open_stage = "DESERIALIZE"
            page._studio_trace("PROJECT_LOAD_BEGIN", official_path=str(requested_path))
            with self._studio_operation("project_deserialize", project_id=project_id):
                from .project_disk import read_for_studio, track_open
                project = loaded_project if loaded_project is not None else read_for_studio(requested_path, load_project)
            official_version = getattr(project, '_studio_disk_version', None)
            from .save_ownership import bind_studio_reader
            bind_studio_reader(project)
            if expected_result_ref:
                from ..recognition.recognition_result import verify_result_reference
                verify_result_reference(expected_result_ref, project=project, project_path=requested_path)
            page._studio_trace("P74C_T0_PROJECT_SELECTED", project_path=project_id)
            page._studio_trace("PROJECT_DESERIALIZED", cue_count=len(read_records_only(project)), media_path=project.media.path)
            if hasattr(page, "_studio_mark_startup_milestone"):
                page._studio_mark_startup_milestone("MEDIA_METADATA_READY", media_path=str(project.media.path or ""))
            open_stage = "RECOVERY"
            with self._studio_operation(
                "project_recovery",
                project_id=project_id,
                media_path=str(project.media.path or ""),
            ):
                if expected_result_ref or disk_reload or not recovery:
                    # Recognition completion names an exact committed revision.
                    # Autosave recovery belongs to explicit normal project open.
                    recovered_autosave = False
                else:
                    if async_recovery:
                        project, recovered_autosave = yield from self._resolve_project_recovery_steps(
                            requested_path, project, single_shot_fn=single_shot_fn)
                    else:
                        project, recovered_autosave = page._resolve_project_recovery(requested_path, project)
                    # The recovered copy is another document than the one bound above.
                    bind_studio_reader(project)
            open_stage = "CONSISTENCY"
            from .subtitle_consistency import validate_project, SubtitleConsistencyError
            from .project_open_preparation import migrate_captions, prepared
            preparation = prepared(project)
            if preparation is not None:
                consistency, recovered_words = preparation[2:4]
            else:
                consistency = validate_project(project, stage="load")
                if not consistency.ok:
                    raise SubtitleConsistencyError(consistency)
                # Run old-project compatibility only at the load boundary, before
                # releasing the previous session. Never restore ASR over edits or
                # synchronously fuzzy-align every edited caption while opening.
                from ..timeline.studio_caption_timeline import recover_caption_words
                from ..timeline.caption_source_receipts import recover_caption_sources
                migrate_captions(project)
                recover_caption_sources(project)
                from .caption_canvas import fit_design_canvas
                if fit_design_canvas(project):
                    page._studio_trace("CAPTION_CANVAS_FITTED", play_res=[project.render_settings["play_res_x"],
                                                                         project.render_settings["play_res_y"]])
                recovered_words = recover_caption_words(project, allow_realign=False)
                # 2026-10-22: automatic speaker groups follow the current rule and
                # the 「默认独立字幕轨」 preference (a cap the user picked is kept).
                from ..recognition.speaker_roles import refresh_automatic_roles
                from .studio_project import speaker_track_preference
                if refresh_automatic_roles(project, speaker_track_preference()):
                    page._studio_trace("SPEAKER_ROLES_REFRESHED", cap=project.studio_state["speaker_roles"]["cap"])
                consistency = validate_project(project, stage="load")
                if not consistency.ok:
                    raise SubtitleConsistencyError(consistency)
            page._studio_trace("SUBTITLE_CONSISTENCY",
                               errors=len(consistency.errors), warnings=len(consistency.warnings),
                               warning_codes=sorted({item.code for item in consistency.warnings}))
            if recovered_words:
                page._studio_trace("CAPTION_WORDS_RECOVERED", count=recovered_words)
            if hasattr(page, "_studio_startup_media_path"):
                page._studio_startup_media_path = str(project.media.path or "")
            primary_asset = project.media_pool[0] if project.media_pool else None
            needs_contract_probe = media_available(project, project.media.path) and bool(
                primary_asset is None
                or int(primary_asset.duration_ms or 0) <= 0
                or "has_video" not in primary_asset.video_metadata
                or "has_audio" not in primary_asset.audio_metadata
                or film_length_in_doubt(project)
            )
            if needs_contract_probe:
                # A cold ffprobe can take seconds on long FLV recordings. It
                # is useful metadata, but it is not required to show the first
                # playable frame; defer it until after the workspace is open.
                page._studio_trace(
                    "MEDIA_CONTRACT_PROBE_DEFERRED",
                    project_id=project_id,
                    media_path=str(project.media.path),
                    suffix=Path(str(project.media.path)).suffix.lower(),
                )
            from ..timeline.studio_edit_sequence import sequence_of
            from ..timeline.studio_media_pool import media_graph_duration_ms, sync_primary_video_track_from_sequence

            if media_graph_duration_ms(project) <= 0:
                sequence = sequence_of(project)
                if int(sequence.source_duration_ms or 0) > 0 or sequence.segments:
                    sync_primary_video_track_from_sequence(project, sequence)
                    primary_asset = project.media_pool[0] if project.media_pool else primary_asset
            page._studio_trace(
                "P74C_T1_MEDIA_POOL",
                asset_id=primary_asset.asset_id if primary_asset is not None else "",
                source=primary_asset.canonical_source if primary_asset is not None else project.media.path,
                container_suffix=Path(str(project.media.path or "")).suffix.lower(),
                duration_ms=int(primary_asset.duration_ms if primary_asset is not None else project.media.duration_ms),
                clip_out_ms=int(
                    project.video_tracks[0].clips[0].timeline_out_ms
                    if project.video_tracks and project.video_tracks[0].clips
                    else 0
                ),
                has_audio=bool(primary_asset and primary_asset.audio_metadata.get("has_audio", True)),
                contract_probe=needs_contract_probe,
                video_metadata=dict(primary_asset.video_metadata) if primary_asset is not None else {},
                audio_metadata=dict(primary_asset.audio_metadata) if primary_asset is not None else {},
                video_codec=str((primary_asset.video_metadata if primary_asset is not None else {}).get("codec") or ""),
                audio_codec=str((primary_asset.audio_metadata if primary_asset is not None else {}).get("codec") or ""),
                video_stream_index=int((primary_asset.video_metadata if primary_asset is not None else {}).get("stream_index", 0) or 0),
                audio_stream_index=int((primary_asset.audio_metadata if primary_asset is not None else {}).get("stream_index", 0) or 0),
                sample_rate=int((primary_asset.audio_metadata if primary_asset is not None else {}).get("sample_rate", 0) or 0),
                channels=int((primary_asset.audio_metadata if primary_asset is not None else {}).get("channels", 0) or 0),
                video_timebase=str((primary_asset.video_metadata if primary_asset is not None else {}).get("timebase") or ""),
                audio_timebase=str((primary_asset.audio_metadata if primary_asset is not None else {}).get("timebase") or ""),
            )
        except Exception as exc:
            from .project_recovery_dialog import RecoveryCancelled
            if isinstance(exc, RecoveryCancelled):
                page._studio_trace('OPEN_CANCELLED', stage='RECOVERY')
                page._project_view_state = previous_view_state if self.session.project is not None else 'hub'
                page._project_opening_path = ''
                page._set_hub_toolbar_mode(self.session.project is None)
                page.hub_loading_label.hide()
                return
            # Record the cause first: 2026-10-22 the process died natively in
            # the toolbar step below and the original exception was never logged.
            page._studio_trace("OPEN_FAILED", stage=open_stage, exception_type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc())
            page._project_view_state = previous_view_state if self.session.project is not None else "hub"
            page._project_opening_path = ""
            page._set_hub_toolbar_mode(self.session.project is None)
            page.hub_loading_label.hide()
            if disk_reload and async_recovery:
                raise  # let the loading screen fail instead of declaring the old document ready
            from .subtitle_consistency import SubtitleConsistencyError
            from ..timeline.studio_caption_timeline import CaptionPathMismatch
            if isinstance(exc, CaptionPathMismatch):
                offer_caption_rescue(page, requested_path, exc)
            elif isinstance(exc, (SubtitleConsistencyError, ProjectValidationError)):
                from .subtitle_consistency_ui import show_load_failure
                show_load_failure(page, requested_path, exc, lambda: self.open_project(
                    requested_path, single_shot_fn=single_shot_fn, skip_dirty_guard=skip_dirty_guard))
            else:
                studio_message_box(page, QMessageBox.Icon.Critical, tr('无法打开项目'), str(exc))
            return
        profile["工程反序列化"] = perf_counter() - profile_mark
        profile_mark = perf_counter()
        yield '建立时间轴'
        if os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1":
            # Recovery, consistency and media hydration have finished. Bind
            # before replacing the live editor, including on disk reload.
            try:
                from ..studio.nested_sequence_ui import pictures_of_this_computer
                from .unified_document import bind, bind_steps
                pictures_of_this_computer(project)
                project._rust_delivery_path = os.path.normcase(os.path.realpath(requested_path))
                if async_recovery:
                    # The window is polished meanwhile; what is done here is not done again below.
                    from ..design.theme_scopes import prepare_steps
                    polishing = prepare_steps(page, branch=page.workspace_splitter)
                    for _ in bind_steps(project):
                        next(polishing, None)
                        yield GUI_YIELD
                else:
                    bind(project)
            except Exception as exc:
                page._project_view_state = previous_view_state if self.session.project is not None else "hub"
                page._project_opening_path = ""
                page._studio_trace("OPEN_FAILED", stage="RUST_DOCUMENT", message=str(exc))
                raise RuntimeError(f"Rust 工程核心无法载入，未切换工程：{exc}") from exc
            from .unified_document import attached, release
            writer = attached(project)
            if writer is not None and writer.unmatched and not disk_reload:
                from .unmatched_history_ui import CONTENT, choose
                what, other = choose(page, requested_path, writer.unmatched, recovered=bool(recovered_autosave))
                page._studio_trace("OPEN_HISTORY_UNMATCHED", message=writer.unmatched, recovered=bool(recovered_autosave), decision=what)
                if what != CONTENT:
                    release(project, wait=False)
                    page._project_view_state = previous_view_state if self.session.project is not None else "hub"
                    page._project_opening_path = ""
                    page._set_hub_toolbar_mode(self.session.project is None)
                    page.hub_loading_label.hide()
                    if what is not None:
                        self._open_other_save(requested_path, other, single_shot_fn, skip_dirty_guard)
                    return
        # Everything that may still forbid the change is asked last, with no way back to the event loop
        # before the editor is replaced: whatever happened while the writer started counts.
        def abandon():
            if os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1":
                from .unified_document import release
                release(project, wait=False)
        from ..studio.studio_readiness import mcp_handoff_allowed, mcp_handoff_done
        if not mcp_handoff_allowed(page, requested_path):
            abandon()
            mcp_handoff_done(page, requested_path)
            page._project_view_state = previous_view_state
            page._project_opening_path = ""
            return
        if disk_reload:
            # Do not retire the current editor until the disk document has
            # loaded, passed the normal consistency and media checks and has its
            # writer.
            from .studio_save import _reload_token
            from .project_dirty_guard import DirtyGuardChoice
            from .project_disk import check_version
            try:
                if (disk_reload != _reload_token(self) or nested_navigation_pending(page)
                        or getattr(page, '_save_conflict', None) != disk_reload[:2]):
                    raise RuntimeError(tr('工程状态已变化，当前修改已保留'))
                check_version(requested_path, official_version)
                if not self.dirty_guard.confirm('重新加载磁盘版本', choice_provider=lambda _: DirtyGuardChoice.DISCARD):
                    raise RuntimeError(tr('工程仍在保存，请稍后重新加载'))
            except BaseException:
                abandon()
                raise
        if self.session.project is not None:
            page._close_project_session("project_switch")
        # Never carry a generated ASS across project boundaries.
        stale_preview = page._preview_path
        page._preview_path = None
        page._ass_generation += 1
        page._pending_motion_replay_cue_id = ""
        page._overlay_cue_id = ""
        # Read-only migration of older projects: keep all raw MOSS labels in
        # the next explicit save/autosave, even if Stage 5 excluded them.
        if "speaker_recovery" not in project.generation_metadata and project.report_path:
            from ..recognition.speaker_recovery import load_candidate_snapshot
            try:
                project.generation_metadata["speaker_recovery"] = load_candidate_snapshot(project)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                project.generation_metadata["speaker_recovery_error"] = str(exc)
        _clear_recovery_notice(page)
        page.project = project
        if os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1":
            # Range edits may be the first operation on an opened document.
            # Bind the owner without forcing an eager history traversal.
            from weakref import ref
            vars(project)["_studio_history_ref"] = ref(self.session.undo_stack)
        from .recognition_evidence_store import keep_while_open
        keep_while_open(project)
        if official_version is not None:
            # Recovery loads a different file, but saves target the official version.
            project._studio_disk_version = official_version
            track_open(project, requested_path)
        other_branch = recovered_autosave and vars(project).pop('_independent_recovery', False)
        page._save_conflict = (id(project), self.session.generation) if other_branch else None
        page._formal_save_error = None
        if disk_reload:
            page.save_state.setToolTip('')
        # Reopening the same path on this page is a new recovery owner.
        from uuid import uuid4
        page._autosave_session_id = uuid4().hex
        source = vars(project).get('_loaded_recovery_source') if recovered_autosave else None
        if source is not None:
            from .studio_project import continue_autosave_from, session_autosave_path
            try:
                continue_autosave_from(session_autosave_path(
                    project.project_id, requested_path, page._autosave_session_id), source[0])
            except OSError as exc:      # the file it came from is gone: nothing left to bring back
                page._studio_trace('RECOVERY_SOURCE_NOT_NOTED', error=str(exc))
        page._subtitle_consistency_result = consistency
        page._manual_selection_hold = False
        visibility = project.studio_state.get("subtitle_track_visibility", {})
        page._subtitle_track_visibility = {
            str(key): bool(value)
            for key, value in visibility.items()
            if str(key).strip()
        } if isinstance(visibility, dict) else {}
        if hasattr(page, "timeline"):
            page.timeline.hidden_speakers = {
                speaker_id for speaker_id, visible in page._subtitle_track_visibility.items()
                if not visible
            }
        hydration_started = perf_counter()
        hydration_mark = hydration_started
        hydration_phases: dict[str, float] = {}

        def mark_hydration(phase: str) -> None:
            nonlocal hydration_mark
            now = perf_counter()
            hydration_phases[phase] = round((now - hydration_mark) * 1000.0, 3)
            hydration_mark = now

        page._studio_trace("PROJECT_ASSIGN", project_path=str(requested_path), cue_count=len(read_records_only(project)))
        self.session.project_path = requested_path.resolve()
        watch = getattr(page,'_watch_recognition_lyrics',None)
        if watch is not None:
            single_shot_fn(0,lambda path=self.session.project_path:watch(path))
        from .unified_document import attached
        if not expected_result_ref and attached(project) is None:
            self._maybe_run_auto_pipeline(project, expected_result_ref=None, refresh_ui=False)
        yield from _gui_slice.checkpoint()
        self.session._cue_lookup = read_lookup(project)
        page._manual_text_baselines = {cue.id: cue.text for cue in read_records_only(project)}
        page._project_view_state = "open"
        page._studio_trace("VIEW_TRANSITION", source="loading", target="open")
        yield from _gui_slice.checkpoint()
        page._project_opening_path = ""
        # Polish the inactive workspace in short turns before Qt shows all
        # its visible controls in a single native transition.
        from ..design.theme_scopes import prepare_steps
        yield from prepare_steps(page, branch=page.workspace_splitter)
        toolbar_steps = getattr(page, '_hub_toolbar_steps', None)
        if toolbar_steps is None:
            page._set_hub_toolbar_mode(False)
        else:
            for _ in toolbar_steps(False):
                yield from _gui_slice.checkpoint()
        page.hub_loading_label.hide()
        yield from _gui_slice.checkpoint()
        page.studio_empty.hide()
        play_res_x = max(1, int(project.render_settings.get("play_res_x", 1920)))
        play_res_y = max(1, int(project.render_settings.get("play_res_y", 1080)))
        page.position_overlay.set_video_size(
            project.media.width,
            project.media.height,
        )
        from ..studio import project_canvas
        project_canvas.refresh(page)
        yield from _gui_slice.checkpoint()
        mark_hydration("project_assignment")
        if hasattr(page, '_queue_open_project_cover'):
            page._queue_open_project_cover()
        yield from _gui_slice.checkpoint()
        self.session.undo_stack.clear()
        self.session.undo_stack.setClean()
        page._recovered_autosave_pending = recovered_autosave
        user_text(page.filename).setText(display_project_name(path=self.session.project_path, project=project))
        try:
            from ..studio.studio_finish_flow import refresh_finish_checklist
            refresh_finish_checklist(page)
        except Exception:  # noqa: BLE001
            pass
        yield from _gui_slice.checkpoint()
        _language = current_language()
        (bind_text(page.save_state, translate('已恢复自动保存（尚未保存）', _language)) if recovered_autosave else bind_text(page.save_state, translate('已保存', _language)))
        mark_hydration("recent_undo_state")
        with self._studio_operation(
            "timeline_model_hydration",
            project_id=project_id,
            media_path=str(project.media.path or ""),
        ):
            page.cue_model.set_project(project)
            page.timeline.set_project(project)
            # A newly opened project now remains paused at zero: publish the
            # total duration here, without waiting for a playback-position tick.
            if hasattr(page, '_sync_timeline_duration_label'):
                from ..timeline.studio_edit_sequence import timeline_duration_ms
                page._sync_timeline_duration_label(timeline_duration_ms(project))
        yield from _gui_slice.checkpoint()
        if hasattr(page, "media_pool_panel"):
            page.media_pool_panel.refresh(project)
        # Project open may consume an existing disk thumbnail, but it must not
        # launch FFmpeg merely because the timeline paints for the first time.
        page.timeline.thumbnail_requests_enabled = False
        if hasattr(page, 'filmstrip_toggle'):
            page.filmstrip_toggle.blockSignals(True)
            page.filmstrip_toggle.setChecked(page.timeline.filmstrip_visible)
            page.filmstrip_toggle.blockSignals(False)
        with self._studio_operation(
            "subtitle_list_population",
            project_id=project_id,
            media_path=str(project.media.path or ""),
        ):
            page._populate_speakers()
            page._qc_terminology = terminology_from_project(project)
        yield from _gui_slice.checkpoint()
        page._pending_qc_cue_ids.clear()
        page._qc_full_scan_pending = False
        mark_hydration("models_timeline_speakers")
        yield '恢复工作区'
        # The loading owner keeps Studio hidden until its current frame is
        # ready. Size that inactive stack page before applying either saved
        # ratios or defaults; visibility and canonical layout stay unchanged.
        prepare_geometry = getattr(page.window(), '_prepare_hidden_studio_geometry', None)
        if callable(prepare_geometry):
            prepare_geometry(page, force_settle=True)
        studio_state = project.studio_state if page._studio_preferences().get("restore_layout", True) is not False else {}
        # Opening a project only reflects its saved display; no undo entry.
        from ..studio.studio_bilingual import sync_controls
        yield from _gui_slice.checkpoint()
        from ..caption_style.bilingual_layout import settings_from_state
        sync_controls(page, settings_from_state(project.studio_state))
        from ..studio.studio_punctuation import sync_controls as sync_punctuation
        sync_punctuation(page)
        yield from _gui_slice.checkpoint()
        from ..studio.studio_chinese_script import sync_controls as sync_chinese_script
        sync_chinese_script(page)
        page.continuous_review_toggle.blockSignals(True)
        page.continuous_review_toggle.setChecked(bool(studio_state.get("continuous_review", False)))
        yield from _gui_slice.checkpoint()
        page.continuous_review_toggle.blockSignals(False)
        page.follow_playhead_toggle.setChecked(bool(studio_state.get("follow_playhead", True)))
        page.snap_toggle.setChecked(bool(studio_state.get("timeline_snap_enabled", True)))
        page._set_timeline_tool(str(studio_state.get("timeline_tool", "selection")))
        yield from _gui_slice.checkpoint()
        saved_track_heights = studio_state.get("timeline_track_heights")
        if isinstance(saved_track_heights, dict):
            # 2026-09-18 VIII：恢复三类轨高（空值=回落默认档位/常量）。
            page.timeline.set_track_heights({
                str(kind): int(value)
                for kind, value in saved_track_heights.items()
                if kind in ("video", "audio", "subtitle") and value
            })
        layout_state = studio_state.get("layout", {})
        yield from _gui_slice.checkpoint()
        if isinstance(layout_state, dict):
            from ..studio.studio_context_tabs import restored_context_tab
            page._last_context_tab = restored_context_tab(layout_state)
            page.context_drawer.setCurrentIndex(page._last_context_tab)
            # 2026-10-18 (user): the cue list and the tool panel open with every
            # project, so nobody misses that they exist. The saved
            # context_collapsed / cue_list_visible / context_visible keys are
            # still written (older readers) but no longer hide a panel on open;
            # 字幕列表 / 工具面板 hide them for the session.
            # 2026-12-16: unless the user has arranged the panels; then that arrangement comes back.
            page.panel_layout.open_for_project()
            # Compatibility: deprecated editor_visible state is deliberately ignored.
            editor_fields = layout_state.get("editor_fields", {})
            if isinstance(editor_fields, dict):
                for field in page._editor_field_visibility:
                    page._set_editor_field_visible(
                        field,
                        bool(editor_fields.get(field, page._editor_field_visibility[field])),
                    )
        # QSplitter defers hide/show geometry. Commit visibility first, then
        # restore ratios against the final available rectangle before media IO.
        from ..design.ui_motion import settle_layout_steps
        page._show_teach_hint("studio")
        yield from settle_layout_steps(page)
        yield from _gui_slice.checkpoint()
        restored = set()
        if isinstance(layout_state, dict):
            for splitter, key, count in ((page.workspace_splitter, 'workspace_sizes', 2),
                                         (page.upper_splitter, 'upper_sizes', 3),
                                         (page.center_splitter, 'center_sizes', 2)):
                sizes = layout_state.get(key)
                if isinstance(sizes, list) and len(sizes) == count == splitter.count():
                    try:
                        sizes = [max(0, int(value)) for value in sizes]
                    except (TypeError, ValueError, OverflowError):
                        continue
                    if not any(sizes):
                        continue
                    splitter.setSizes(sizes)
                    splitter.refresh()
                    restored.add(key)
        side_sizes = page.upper_splitter.sizes()
        # A side panel saved dragged down to nothing (or squeezed out by a
        # narrow window) is open but invisible: give both their default widths.
        squeezed = len(side_sizes) == 3 and (
            side_sizes[0] < max(120, page.cue_list_panel.minimumSizeHint().width() // 2)
            or side_sizes[2] < max(120, page.context_panel.minimumSizeHint().width() // 2))
        if squeezed:
            total = max(900, sum(side_sizes))
            context = min(480, max(380, round(total * 0.24)))
            left = min(420, max(page.cue_list_panel.minimumWidth(), round(total * 0.22)))
            page.upper_splitter.setSizes([left, max(360, total - left - context), context])
        yield from _gui_slice.checkpoint()
        page._apply_default_workspace_layout(
            upper='upper_sizes' not in restored and not squeezed,
            timeline='workspace_sizes' not in restored,
        )
        page.panel_layout.project_opened()
        from ..diagnostics.editor_diagnostics import record
        record('studio.layout.restored', reason='project_open', restored=sorted(restored),
               upper=page.upper_splitter.sizes(), workspace=page.workspace_splitter.sizes(),
               center=page.center_splitter.sizes(), source_width=page.source_tabs.width(),
               screen=page.screen().name(), dpr=page.devicePixelRatioF())
        mark_hydration("layout_restore")
        # 2026-09-19 进工程提速轮：布局恢复是单块最大的主线程阶段（实测 ~700ms），
        # 在其后插入 yield 让就绪门有机会重绘进度/阶段，避免"只剩一个不动的转圈"。
        yield '恢复界面布局'
        yield '准备字幕'
        from ..timeline.studio_edit_sequence import projected_cues
        view_cues = projected_cues(project)
        if library_view is not None:
            studio_state = library_view.prepare(project, self.session.project_path, studio_state, view_cues)
        saved_cue_id = str(studio_state.get("last_selected_cue") or "")
        valid_cue_ids = {cue.id for cue in view_cues}
        yield from _gui_slice.checkpoint()
        getattr(page, '_select_cue_observation', page.select_cue)(
            saved_cue_id
            if saved_cue_id in valid_cue_ids
                else (view_cues[0].id if view_cues else "")
        )
        # Restoring the inspector is not a fresh user selection. Review uses
        # the playhead until a real table/timeline/canvas selection is made.
        page.timeline.explicit_subtitle_id = ''
        page._caption_canvas_edit_target = None
        mark_hydration("cue_selection")
        yield from _gui_slice.checkpoint()
        # 选中/可见窗/播放头恢复是第二大的单块主线程阶段（实测 ~450ms），同样切块。
        yield '恢复播放位置'
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        duration = timeline_duration_ms(project)
        saved_zoom = studio_state.get("zoom")
        yield from _gui_slice.checkpoint()
        saved_view = studio_state.get('timeline_view')
        explicit_view = (isinstance(saved_view, dict) and saved_view.get('mode') in ('manual', 'fit', 'initial')
                         and isinstance(saved_view.get('duration_ms'), int) and saved_view['duration_ms'] >= 1000)
        if saved_zoom is None:
            visible_duration = min(60_000, max(1000, duration))
        else:
            try:
                zoom = max(.01, float(saved_zoom))
            except (TypeError, ValueError):
                zoom = 1.0
            # Legacy zoom=1 must not turn a multi-hour project into a
            # 10,000-cue paint operation on every selection.
            visible_duration = min(
                300_000,
                max(1000, round(duration / zoom)),
                max(1000, duration),
            )
        if explicit_view:
            visible_duration = saved_view['duration_ms']
        yield from _gui_slice.checkpoint()
        maximum_scroll = max(0, duration + page.timeline._tail_padding_ms(visible_duration) - visible_duration)
        page.timeline.set_visible_window(
            min(maximum_scroll, max(0, int(studio_state.get("scroll_ms", 0) or 0))),
            visible_duration,
        )
        if explicit_view:
            if saved_view['mode'] == 'fit':
                page.timeline.fit_all_time()
            else:
                page.timeline._view_mode = saved_view['mode']
        playhead_ms = min(
            duration, max(0, int(studio_state.get("playhead_ms", 0) or 0))
        )
        yield from _gui_slice.checkpoint()
        active_v1 = next(
            (
                clip
                for track in project.video_tracks
                if track.id == "V1" and track.enabled
                for clip in track.clips
                if clip.enabled and clip.timeline_in_ms <= playhead_ms < clip.timeline_out_ms
            ),
            None,
        )
        page._studio_trace(
            "P74C_T2_ACTIVE_V1",
            playhead_ms=playhead_ms,
            clip_id=active_v1.id if active_v1 is not None else "",
            source_out_ms=int(active_v1.source_out_ms if active_v1 is not None else 0),
        )
        page.timeline.set_playhead(playhead_ms)
        if page._playhead_centered() and library_view is None:
            page.timeline.center_playhead(playhead_ms, force=True)
        mark_hydration("timeline_window")
        yield from _gui_slice.checkpoint()
        if project.generation_metadata.get('display_overlap_audit',{}).get('status') != 'user_undone':
            from ..subtitle_rules.display_timing import project_display_tail_plan
            cached_tail=getattr(project, '_prepared_display_tail', None)
            from .project_open_preparation import tail_key
            qc_revision=tail_key(project)
            if cached_tail is not None and cached_tail[0] == qc_revision:
                ends,audit=cached_tail[1]
            else:
                ends,audit=project_display_tail_plan(project)
                project._prepared_display_tail=(qc_revision,(ends,audit))
            page._pending_display_handoffs_preview = {"project_id": project.project_id, "ends": ends, "audit": audit}
            if ends:
                bind_text(page.save_state, '发现{value0}条可预览的显示边界修复，确认后应用；原始工程保持。', property='toolTip', value0=len(ends))
        missing_fonts = missing_project_fonts(project)
        if missing_fonts:
            message = "缺失字体: " + "、".join(missing_fonts)
            page.save_state.setText(message)
            bind_text(page.save_state, '压制前请安装字体或在样式中选择已安装字体。', property='toolTip')
        if hasattr(page, "_set_subtitle_editor_visible"):
            page._set_subtitle_editor_visible(False)
        yield from _gui_slice.checkpoint()
        page._studio_trace("WORKSPACE_READY", project_path=str(self.session.project_path), cue_count=len(read_records_only(project)))
        if hasattr(page, "_studio_mark_startup_milestone"):
            page._studio_mark_startup_milestone("TIMELINE_INTERACTIVE")
        mark_hydration("timeline_interactive")
        from ..design.theme_scopes import prepare_steps
        yield from prepare_steps(page)
        yield '准备播放器'
        page._studio_trace(
            "PROJECT_UI_HYDRATION",
            project_path=str(self.session.project_path),
            cue_count=len(read_records_only(project)),
            total_ms=round((perf_counter() - hydration_started) * 1000.0, 3),
            phases_ms=hydration_phases,
        )
        profile["界面与时间轴构建"] = perf_counter() - profile_mark
        profile_mark = perf_counter()
        page._initial_preview_timer.stop()
        page._opening_preview_tail = None
        yield from _gui_slice.checkpoint()
        profile["ASS 后台调度"] = perf_counter() - profile_mark
        profile_mark = perf_counter()
        untitled = not str(project.media.path or "").strip()
        media_exists = media_available(project, project.media.path)
        yield from _gui_slice.checkpoint()
        page.relink_button.setVisible(not media_exists and not untitled)
        playable_source = project.media.path if media_exists else next(
            (asset.canonical_source for asset in project.media_pool if not asset.offline), '')
        if playable_source:
            page._set_media_ingest_state("READY")
            page._studio_trace("MEDIA_LOAD", media_path=project.media.path)
            page._studio_trace("P74C_T3_MPV_LOAD_REQUEST", media_path=project.media.path)
            open_stage = "MEDIA_LOAD"
            try:
                with self._studio_operation(
                    "mpv_loadfile",
                    project_id=project_id,
                    media_path=str(project.media.path),
                ):
                    # Establish the new project's primary source clock BEFORE
                    # load() publishes its initial position. A previous V2
                    # mapping would interpret a deep source offset as project
                    # time and jump beyond the new project's end.
                    page._refresh_edit_playback_state()
                    page.video.set_project_time_mapping(enabled=False)
                    restore_seconds = None
                    if playhead_ms >= 0:
                        # The saved playhead is TIMELINE time. A trimmed
                        # (mapped) sequence must restore mpv at the mapped
                        # SOURCE position, or the opening frame shows the
                        # deleted head.
                        from ..timeline.studio_edit_sequence import sequence_of
                        from ..timeline.studio_sequence_mapper import restore_source_seconds

                        restore_seconds = restore_source_seconds(
                            sequence_of(project), playhead_ms
                        )
                    # Restore the actual clip instance and the same content-clock
                    # artifact used by the compositor/audio/task renderer. Opening
                    # the original FLV first seeks in its discontinuous PTS domain
                    # and can time out before the deferred proxy rebind is allowed.
                    target_resolver = getattr(page, "_multitrack_preview_target", None)
                    from ..timeline.studio_edit_sequence import timeline_duration_ms
                    from ..timeline.studio_sequence_mapper import open_preview_position
                    logical_ms, preview_ms, target, tail = open_preview_position(
                        playhead_ms, timeline_duration_ms(project),
                        target_resolver if callable(target_resolver) else lambda _ms: None)
                    page._opening_preview_tail = (dict(tail, project=project, requested_at=perf_counter(),
                                                        logical_ms=logical_ms, fallback_used=False) if tail else None)
                    if target:
                        playable_source = str(target["source_path"])
                        restore_seconds = int(target["source_ms"]) / 1000.0
                    elif hasattr(page, "_preview_media_path"):
                        playable_source = page._preview_media_path(playable_source)
                    page._studio_trace(
                        "MEDIA_RESTORE_SEEK",
                        playhead_ms=playhead_ms,
                        preview_ms=preview_ms,
                        restore_reason='last_clip_interior' if tail else 'timeline_cursor',
                        restore_seconds=restore_seconds,
                        sequence=sequence_of(project).id if hasattr(sequence_of(project), "id") else "",
                        media_path=str(playable_source),
                    )
                    if target and target.get("mode") == "audio_only":
                        page._studio_mark_startup_milestone("AUDIO_GRAPH_PREVIEW_REQUESTED", media_path=str(playable_source))
                    else:
                        page._studio_mark_startup_milestone("MPV_LOADFILE_SENT", media_path=str(project.media.path))
                        page._loading_project_media = True
                        try:
                            page.video.load(playable_source, "", start_seconds=restore_seconds)
                        finally:
                            page._loading_project_media = False
                        page._studio_mark_startup_milestone(
                            "MPV_LOAD_REQUEST_QUEUED", media_path=str(getattr(page.video, "_media_path", "") or project.media.path))
                page._studio_trace("P74C_T4_MPV_PATH", media_path=str(getattr(page.video, "_media_path", "") or project.media.path))
                page._preview_timer.start(0)
                if hasattr(page, "_reload_edit_playback"):
                    with self._studio_operation(
                        "post_open_reload_edit_playback",
                        project_id=project_id,
                        media_path=str(project.media.path or ""),
                    ):
                        page._reload_edit_playback()
                # Bind the actual project media graph immediately.  This is
                # especially important for audio-only projects: without the
                # first target resolution MpvCanvas keeps its video startup
                # gate and the timeline never adopts mpv's audio time-pos.
                if hasattr(page, "_sync_multitrack_preview_at"):
                    with self._studio_operation(
                        "post_open_multitrack_sync",
                        project_id=project_id,
                        media_path=str(project.media.path or ""),
                    ):
                        page._sync_multitrack_preview_at(preview_ms)
            except Exception as exc:
                page.relink_button.setVisible(True)
                bind_text(page.save_state, translate('媒体加载失败 · 工程仍已打开', current_language()))
                page._studio_trace("MEDIA_LOAD_FAILED", stage=open_stage, exception_type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc())
            profile["mpv 初始化与媒体解析"] = perf_counter() - profile_mark
            profile_mark = perf_counter()
            open_stage = "WAVEFORM"
            try:
                with self._studio_operation(
                    "waveform_scheduling",
                    project_id=project_id,
                    media_path=str(project.media.path),
                    blocking_ui_thread=True,
                ):
                    page._studio_mark_startup_milestone("WAVEFORM_REQUESTED", media_path=str(project.media.path))
                    page._generate_project_waveforms()
            except Exception as exc:
                page._studio_trace("OPEN_FAILED", stage=open_stage, exception_type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc())
            profile["波形缓存调度"] = perf_counter() - profile_mark
        else:
            page._set_media_ingest_state("EMPTY")
            if untitled:
                bind_text(page.save_state, translate('空白工程 · 拖入视频或音频', current_language()))
                bind_text(page.save_state, '把媒体拖到预览区即可开始剪辑。', property='toolTip')
            else:
                _offline_language = current_language()
                (bind_text(page.save_state, translate('素材离线 · 自动保存已恢复', _offline_language)) if recovered_autosave else bind_text(page.save_state, translate('素材离线', _offline_language)))
                bind_text(page.save_state, translate('使用链条按钮重新定位源媒体，工程字幕仍可编辑。', _offline_language), property='toolTip')
            page._preview_timer.start(0)
            if not untitled:
                page._set_media_ingest_state("READY")
                page._sync_multitrack_preview_at(playhead_ms)
        if hasattr(page, "_sync_video_empty_state"):
            page._sync_video_empty_state()
        yield from _gui_slice.checkpoint()
        if hasattr(page, 'media_availability'):
            page.media_availability.refresh()
        from ..studio.studio_analysis_request import highlight_surface
        if highlight_surface(page) is not None:
            # Bind the clip assistant to THIS project now, then find/validate
            # the same-name XML beside the original source in the background.
            page._schedule_danmaku_discovery()
        if stale_preview:
            single_shot_fn(1_000, lambda stale=stale_preview: stale.unlink(missing_ok=True))
        profile["窗口打开总计"] = perf_counter() - profile_started
        yield from _gui_slice.checkpoint()
        import weakref
        page._position_owner = weakref.ref(project)
        page.last_open_profile = profile
        page._studio_trace("OPEN_FINISHED", project_path=str(self.session.project_path), cue_count=len(read_records_only(project)), media_exists=media_exists)
        # A successful open settles any pending recognition reload; failures
        # keep it so the next Studio entry retries automatically.
        if getattr(page, "_versions_enabled", False):
            from .version_service import opened
            opened(page, self.session.project_path)
        page._pending_recognition_reload = ""
        if not expected_result_ref and attached(project) is not None:
            self._maybe_run_auto_pipeline(project, refresh_ui=True)     # a step: there has to be a history to put it in
        if needs_contract_probe and media_exists and hasattr(page, "_schedule_project_media_probe"):
            page._schedule_project_media_probe(project, project_id)
        yield from _gui_slice.checkpoint()
        def deferred_open_analysis() -> None:
            if page.project is not project or page._project_view_state != "open":
                return
            media_value = str(project.media.path or "")
            with self._studio_operation(
                "review_model_build",
                project_id=project_id,
                media_path=media_value,
                blocking_ui_thread=True,
            ):
                page._refresh_review_risks()
            with self._studio_operation(
                "cue_summary_build",
                project_id=project_id,
                media_path=media_value,
                blocking_ui_thread=True,
            ):
                page._refresh_cue_list_summary()
            page._studio_trace("STUDIO_BACKGROUND_ANALYSIS_READY", project_id=project_id)
        # Let the first playable state reach the event loop before full QC and
        # counters run. Review filters still invoke the same analysis eagerly.
        # Run first-screen summaries before readiness is released. This used
        # to be an untracked zero-timer AFTER UI_READY, blocking first play.
        yield '建立首屏索引'
        deferred_open_analysis()
        if consistency.warnings:
            from .subtitle_consistency_ui import show_alignment_warning
            show_alignment_warning(page, consistency)
        from .unified_storage import newer_backup
        if other_branch:
            from .studio_save import show_save_conflict
            show_save_conflict(page)
        elif (unreadable := vars(project).pop('_unreadable_recovery_point', None)) is not None:
            if vars(project).pop('_recovery_changed_during_choice', False):
                bind_text(page.save_state, tr('选择期间工程或恢复点已改变，未采用或删除，请重新打开。'))
            elif vars(project).pop('_recovery_owner_uncertain', False):
                bind_text(page.save_state, tr('恢复点的来源不符或已改变，未采用，原文件已保留。'))
            else:
                bind_text(page.save_state, translate('较新的自动恢复点坏了，打开的是上次保存的内容', current_language()))
            page.save_state.setToolTip(unreadable)
            _show_recovery_notice(page, unreadable, label='⚠ 恢复需核对')
        elif (short := vars(project).pop('_short_recovery_point', None)) is not None:
            bind_text(page.save_state, translate('最后一次自动保存没有写完，已恢复到再前一次的内容', current_language()))
            page.save_state.setToolTip(short)
            _show_recovery_notice(page, short)
        elif (later := newer_backup(self.session.project_path)) is not None:
            bind_text(page.save_state, translate('这个工程文件比旁边的上一次保存还旧，可能被同步软件还原过', current_language()))
            page.save_state.setToolTip(translate('较新的那份会保留在旁边：', current_language()) + str(later))

        def _rearm_timeline_thumbnails() -> None:
            # 2026-09-18 III：打开路径在首绘前禁用了缩略图请求（防 ffmpeg
            # 风暴），但此前没有任何恢复点——整个会话轨道缩略图零请求（用户
            # "FLV 视频轨道没有预览缩略图"，全天日志 0 缩略图事件）。首屏
            # 已绘制定格，此处恢复请求并重绘一次让可见段开始生成。
            timeline = getattr(page, "timeline", None)
            if timeline is not None and page.project is not None:
                timeline.thumbnail_requests_enabled = True
                timeline.update()

        single_shot_fn(0, _rearm_timeline_thumbnails)
        # Project cover generation belongs to media ingest/project library,
        # never the Studio open path.
        single_shot_fn(
            0,
            lambda: page.ensure_active_subtitle_renderer(reason="project_open"),
        )

        if not async_recovery and page.project is project:
            self.record_successful_open()

    def record_successful_open(self):
        """Only after final hydration (or after the visible readiness gate)."""
        self._remember_recent_project(self.session.project_path, background_index=True)
        window = self.page.window()
        owner = window.parentWidget() if window is not None else None
        if owner is not None and hasattr(owner, "_refresh_studio_entry_card"):
            owner._refresh_studio_entry_card()

    def _recovery_choice(self, candidate: Path) -> str:
        from .project_recovery_dialog import RecoveryDialog, RecoveryChoice
        request = getattr(self, '_sync_recovery_request', None) or RecoveryChoice(
            candidate, Path(getattr(self.page, '_project_opening_path', '') or '.'))
        box = RecoveryDialog(self.page, request)
        readiness = getattr(self.page, "_readiness", None)
        with (readiness.user_wait() if hasattr(readiness, "user_wait") else nullcontext()):
            box.exec()
        choice = box.choice
        box.deleteLater()
        return choice

    @observed('project.recover')
    def _resolve_project_recovery(
        self, project_path: Path, official: SubtitleProject, *, single_shot_fn
    ) -> tuple[SubtitleProject, bool]:
        steps = self._resolve_project_recovery_steps(project_path, official, single_shot_fn=single_shot_fn)
        try:
            while True:
                self._sync_recovery_request = request = next(steps)
                request.choice = self.page._recovery_choice(request.candidate)
        except StopIteration as done:
            return done.value
        finally:
            self._sync_recovery_request = None
            steps.close()

    def _open_other_save(self, path, found, single_shot_fn, skip_dirty_guard):
        """The user took another save of a project whose history and content disagree: ``found``, or the saved project itself."""
        if found is not None:
            from .damaged_project import put_back
            try:
                put_back(path, found)
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self.page, tr('编辑历史和内容对不上'), tr('没有换成，原文件没有改动：{reason}', reason=str(exc)))
                return
        self.open_project(path, single_shot_fn=single_shot_fn, skip_dirty_guard=skip_dirty_guard, recovery=False)

    def _resolve_project_recovery_steps(self, project_path, official, *, single_shot_fn):
        from .project_recovery_dialog import RecoveryChoice, RecoveryCancelled
        page = self.page
        inspection = official.__dict__.pop('_recovery_inspection', None)
        if inspection is not None and inspection.matches(project_path, official):
            candidate = Path(inspection.candidate)
        else:
            inspection = None
            candidate = recovery_to_offer(project_path, official=official)
        page._studio_trace(
            "RECOVERY",
            official_path=str(project_path),
            autosave_path=str(candidate) if candidate else "",
            decision="none" if candidate is None else "inspect",
        )
        if candidate is None:
            return official, False
        from .studio_project import project_content_fingerprint
        official_fingerprint = (inspection.official_fingerprint if inspection is not None
                                else project_content_fingerprint(official))
        if inspection is not None and inspection.equivalent:
            page._studio_trace(
                "RECOVERY",
                official_path=str(project_path),
                autosave_path=str(candidate),
                chosen_path=str(project_path),
                decision="official_unchanged_fast",
            )
            return official, False
        try:
            page._studio_trace('RECOVERY_CANDIDATE_READ_BEGIN', autosave_path=str(candidate))
            if inspection is not None and inspection.invalid:
                raise ProjectValidationError('自动恢复副本未通过读取检查')
            recovered = inspection.recovered if inspection is not None else load_recovery_point(candidate, project_path)
            from .studio_project import autosave_effective_mtime_ns
            from .project_read_cache import identity
            from .project_recovery_inspection import signature
            files = signature(candidate)
            if (getattr(recovered, "project_id", None) != getattr(official, "project_id", None)
                    or files != getattr(recovered, '_loaded_recovery_signature', files)):
                raise ProjectValidationError('恢复文件已发生变化')
            loaded_source = (candidate, identity(candidate), autosave_effective_mtime_ns(candidate))
            page._studio_trace('RECOVERY_CANDIDATE_READ_END', cue_count=len(read_records_only(recovered)))
            if inspection is None and project_content_fingerprint(recovered) == official_fingerprint:
                page._studio_trace("RECOVERY", official_path=str(project_path), autosave_path=str(candidate), chosen_path=str(project_path), decision="official_unchanged")
                return official, False
            from .project_recovery_inspection import missing_saved_history
            independent = missing_saved_history(project_path, official, candidate, recovered)
        except (OSError, ProjectValidationError):
            page._studio_trace("RECOVERY", official_path=str(project_path), autosave_path=str(candidate), chosen_path=str(project_path), decision="official_invalid_autosave")
            official.__dict__['_unreadable_recovery_point'] = str(candidate)
            return official, False
        from ..app.application_settings import effective_recovery_policy
        policy = effective_recovery_policy(page._studio_preferences())   # 2026-11-15: "auto" unless chosen
        # A copy or reload in this new window must not discard a peer's
        # independently owned recovery point along with this window's drafts.
        def accept_recovery():
            if independent:
                recovered._independent_recovery = True
            else:
                recovered._loaded_recovery_source = loaded_source
            return recovered, True

        if policy == "auto":
            page._studio_trace("RECOVERY", official_path=str(project_path), autosave_path=str(candidate), chosen_path=str(candidate), decision="auto_recover")
            single_shot_fn(100, lambda: QToolTip.showText(QCursor.pos(), "已自动恢复较新的自动保存版本", page))
            return accept_recovery()
        if policy == "official":
            page._studio_trace("RECOVERY", official_path=str(project_path), autosave_path=str(candidate), chosen_path=str(project_path), decision="policy_official")
            single_shot_fn(100, lambda: QToolTip.showText(QCursor.pos(), "已按偏好打开正式保存版本", page))
            return official, False
        from .project_recovery_inspection import checkpoint_listing
        original = signature(project_path)
        inventory = checkpoint_listing(project_path, official)
        error = ''
        while True:
            request = RecoveryChoice(candidate, project_path, error)
            yield request
            choice = request.choice
            if choice == 'cancel':
                raise RecoveryCancelled()
            if (signature(candidate) != files or signature(project_path) != original
                    or checkpoint_listing(project_path, official) != inventory):
                official._unreadable_recovery_point = str(candidate)
                official._recovery_changed_during_choice = True
                return official, False
            if choice != 'ignore':
                break
            try:
                from .studio_project import decline_autosave
                decline_autosave(candidate)
                break
            except OSError as exc:
                error = str(exc)
                page._studio_trace('RECOVERY_DELETE_FAILED', error=error)
        if choice == "recover":
            page._studio_trace("RECOVERY", official_path=str(project_path), autosave_path=str(candidate), chosen_path=str(candidate), decision="recover")
            return accept_recovery()
        page._studio_trace("RECOVERY", official_path=str(project_path), autosave_path=str(candidate), chosen_path=str(project_path), decision="official")
        return official, False

    def _populate_speakers(self) -> None:
        page = self.page
        project = self.session.project
        meta = read_fields(project,'generation_metadata') if project else {}
        ref = getattr(meta,'refs',{}).get('speaker_recovery',{})
        pending = ref['needs_confirmation'] if 'needs_confirmation' in ref else bool(meta.get('speaker_recovery',{}).get('needs_confirmation'))
        if hasattr(page, "speaker_manager_button"):
            bind_text(page.speaker_manager_button, '说话人管理')
            if pending:
                from ..recognition.speaker_recovery import confirmation_message
                bind_text(page.speaker_manager_button, tr('说话人身份需要确认，点击打开说话人管理。') if ref else confirmation_message(meta['speaker_recovery']), property='toolTip')
            else:
                bind_text(page.speaker_manager_button, '说话人管理与 MOSS 缓存恢复', property='toolTip')
        page.speaker.blockSignals(True)
        page.speaker.clear()
        if project:
            values = list(dict.fromkeys(
                [speaker.id for speaker in project.speakers]
                + [cue.speaker_id for cue in read_records_only(project)]
            ))
            for speaker_id in values or ["S00"]:
                name = next(
                    (
                        speaker.name or speaker.id
                        for speaker in project.speakers
                        if speaker.id == speaker_id
                    ),
                    speaker_id,
                )
                page.speaker.addItem(name, speaker_id)
        page.speaker.blockSignals(False)

    @observed('project.save')
    def save(self, *, save_project_fn=save_project, message_box_fn=studio_message_box, on_finished=None):
        from .studio_save import request_formal_save
        return request_formal_save(self, save_project_fn=save_project_fn,
                                   message_box_fn=message_box_fn, on_finished=on_finished)

    def bind_export_saves(self, workspace):
        """Queued jobs may outlive their export widget and the editing session."""
        relay = _QueuedExportSave.instance()
        page_ref, project_ref = ref(self.page), ref(self.session.project)
        generation = self.session.generation

        def queued_success():
            relay.completed.emit(page_ref, project_ref, generation)

        workspace.video_export_succeeded.connect(
            lambda _path: self.save_after_video_export(project_ref(), generation))
        workspace.on_queued_video_success = queued_success

    def save_after_video_export(self, project, generation):
        """Silently save the still-current exporting session through formal persistence."""
        target = self.session.project_path
        if (project is None or self.session.project is not project
                or self.session.generation != generation or target is None
                or Path(target).suffix.lower() != PROJECT_SUFFIX
                or getattr(self.page, '_close_requested', False)
                or (self.session.undo_stack.isClean() and not self.page._recovered_autosave_pending)):
            return None
        from .studio_save import request_formal_save
        return request_formal_save(self, save_project_fn=save_project, message_box_fn=None,
                                   interactive=False)
