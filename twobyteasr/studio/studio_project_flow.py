"""Project open/navigation flow for Subtitle Studio."""

from __future__ import annotations

from ..diagnostics.studio_events import observed
from ..i18n import bind_text, tr, current_language

import os
from pathlib import Path
from PySide6.QtCore import (QTimer)
from ..playback.audio_playback_graph import AudioPlaybackGraph
from .studio_helpers import probe_media_identity
from ..projects.studio_project import (PROJECT_SUFFIX, SubtitleProject, studio_settings_path)
from ..design.studio_theme import (STUDIO_MEDIA_SUFFIXES, studio_message_box)

class StudioProjectFlowMixin:
    """Feature-domain mixin; host class provides widgets and state."""

    def open_project_dialog(self) -> None:
        return self.project_controller.open_project_dialog()

    def most_recent_project(self) -> str:
        return self.project_controller.most_recent_project(settings_path_fn=studio_settings_path)

    def recent_project_records(self) -> list[dict[str, object]]:
        return self.project_controller.recent_project_records(settings_path_fn=studio_settings_path)

    def _remember_recent_project(self, path: Path) -> None:
        return self.project_controller._remember_recent_project(path, settings_path_fn=studio_settings_path)

    def _ensure_project_cover(self, project_path: Path, project: SubtitleProject) -> Path | None:
        return self.project_controller._ensure_project_cover(project_path, project)

    def _relink_media(self) -> None:
        from ..projects.version_service import snapshot
        snapshot(self, "更换源视频前")
        return self.project_controller._relink_media(
            probe_media_identity_fn=probe_media_identity, message_box_fn=studio_message_box
        )

    def _confirm_leave_project(self, message: str, *, on_saved=None) -> bool:
        return self.project_controller.dirty_guard.confirm(message.rstrip("？?"), on_saved=on_saved)

    def _request_back(self) -> None:
        export = getattr(self, "export_workspace", None)
        if export is not None and export.isVisible():
            export._back()
            return
        if self.project is not None and getattr(self, "_project_view_state", "") == "open":
            self._request_return_library()
            return
        self._request_return_home()

    def _request_return_library(self) -> None:
        # 2026-11-20 (user): 保存 in this prompt saved and then stayed in the
        # project; leaving took a second click. The save runs in the background
        # queue, so confirm() answers "not yet" and the leave must resume once
        # the save is done. The resume re-checks the dirty state: a failed save
        # asks again instead of dropping the changes.
        if not self._confirm_leave_project("返回工程库前是否保存当前兔白字幕修改？",
                                           on_saved=lambda: self.show_project_hub()):
            return
        self.show_project_hub(skip_dirty_guard=True)

    def _request_return_home(self) -> None:
        # Home is a page switch, not a project close. Keep the one live session
        # (including undo, selection, scroll and edit position); library / open
        # another project / application exit still own their dirty-save guards.
        from ..exports.foreground_export_leave import prepare_to_leave
        if not prepare_to_leave(getattr(self, 'export_workspace', None), then=lambda: self._request_return_home()):
            return
        readiness = getattr(self, '_readiness', None)
        if readiness is not None and readiness.active:
            readiness.cancel(navigate=False)
        self.video.set_paused(True)
        if hasattr(self, 'source_monitor'):
            self.source_monitor.pause()
        self._close_export_workspace()
        self._studio_trace('PROJECT_SUSPENDED', project_path=str(self.project_path or ''))
        self.return_requested.emit()

    @observed('project.close')
    def _close_project_session(self, reason: str = "") -> int:
        owner = self.window() if hasattr(self, "window") else None
        center = getattr(owner, "user_tasks", None)
        if center and center.service.pending and getattr(self, "project_path", None):
            center.service.send("close", str(self.project_path))
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(owner.mapToGlobal(owner.rect().center()),
                              "任务中心的独立文件工作会继续。绑定当前工程的工作将取消。", owner)
        paint = getattr(self, 'paint_card', None)
        if paint is not None:
            paint.finish_stroke()           # 2026-12-11 (M3): nothing of this project stays under the pen
        self._closing_project = True
        try:
            return StudioProjectFlowMixin._close_project_session_owned(self, reason)
        finally:
            self._closing_project = False

    def _close_project_session_owned(self, reason: str = "") -> int:
        """Explicit project-close / replacement boundary; page services persist."""
        from time import perf_counter

        from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE

        from .library_resume import remember
        remember(self)
        close_t0 = perf_counter()
        if hasattr(self, '_listen_project_closed'):
            self._listen_project_closed()               # 智能听校 ends with the project it was reading
        if getattr(self, '_shot_review', None) is not None:
            from .shot_review_ui import dispose
            dispose(self)
        cache = getattr(self, '_render_work_area', None)
        if cache is not None:
            cache.invalidate()
        from .project_loudness_panel import retire_gain_controls
        retire_gain_controls(self)
        seek=getattr(self,'_caption_seek_preparation',None)
        if seek is not None:seek.cancel()
        preparation=getattr(self,'_caption_range_preparation',None)
        if preparation is not None:preparation.cancel()
        readiness = getattr(self, "_readiness", None)
        # During hydration, project_switch retires the old project inside
        # the NEW readiness request. That request must remain active.
        if readiness is not None and readiness.active and reason != "project_switch":
            readiness.cancel(navigate=False)
        previous_path = str(self.project_path or "")
        parked_project, parked_store = self.project, getattr(self, '_revision_store', None)
        parked_consistency = getattr(self, '_subtitle_consistency_result', None)
        if parked_project is not None:
            from ..projects.recognition_evidence_store import let_go
            let_go(parked_project.project_id, self.project_path or None)
        keep_clean = (reason == 'project_hub' and self.undo_stack.isClean()
                      and parked_consistency is not None and not getattr(self, '_recovered_autosave_pending', False))
        self._danmaku_generation = getattr(self, '_danmaku_generation', 0) + 1
        style_controller=getattr(self,'style_controller',None)
        if style_controller is not None:style_controller.cancel_pending_application()
        if getattr(self, '_canvas_editor', None) is not None:
            self._cancel_canvas_inline_edit()
        from .studio_source_monitor import close_source_monitor
        close_source_monitor(self)
        for name in ('_highlight_source_view', '_highlight_range_editor'):
            dialog = getattr(self, name, None)
            if dialog is not None and self._widget_alive(dialog):
                dialog.close()
        if getattr(self, '_review_mode', False):
            # Review belongs to this project: its scope and narrowed filter
            # would otherwise hide the captions of the next one.
            self._set_review_mode(False)
        self._review_edit_lock = None
        self._caption_canvas_edit_target=None
        release_review = getattr(self, '_release_review_playback', None)
        if callable(release_review):
            release_review()
        self._retire_review_publication()
        self._recognition_running = False
        self._recognition_cancelling = False
        self._recognition_speech_recovery = False
        self._recognition_subtitle_task = None
        self._recognition_status_sticky = ''
        from .studio_analysis_request import cancel_analysis
        cancel_analysis(self)
        self._composition_keep_resynced = False
        if hasattr(self, 'source_monitor'):
            self.source_monitor.reset()
            self.source_tabs.setCurrentIndex(0)
        self._cancel_media_ingest()
        firered_candidate = getattr(self, '_firered_candidate_token', None)
        if firered_candidate is not None:
            firered_candidate.cancel()
        self._resource_governor.set_dragging(False)
        self._resource_governor.set_playback(False)
        ai_cancel = getattr(self, "_ai_cancel_event", None)
        if ai_cancel is not None:
            ai_cancel.set()
        self._ai_request_generation += 1
        self._ai_provider_probe_generation += 1
        self._ai_variant_preview_generation += 1
        retire_cards = getattr(self, "_retire_ai_variant_cards", None)
        if retire_cards is not None:
            retire_cards(project_closed=True)
        self._advanced_preview_generation += 1
        self._ass_generation += 1
        self._autosave_generation += 1
        # Closing a project revokes all pixel producers, including the ones
        # that bypass QWidget visibility and the GUI overlay registry.
        # Both are children of this page: close() alone left one of each per
        # opened project alive, each still holding that project (~10 MB).
        scene = getattr(self, "_caption_scene", None)
        if scene is not None:
            scene.close()
            scene.deleteLater()
            self._caption_scene = None
        cache = getattr(self, "_caption_playback_cache", None)
        if cache is not None:
            cache.close()
            cache.deleteLater()
            self._caption_playback_cache = None
        self._revoke_advanced_preview(reason="project_close")
        actor = getattr(self, "_ass_actor", None)
        if actor is not None:
            from .reopen_ass_preview import StudioPreviewActor
            if keep_clean and isinstance(actor, StudioPreviewActor):
                actor.invalidate_cache(parking=parked_store)
            else:
                actor.invalidate_cache()
        for timer_name in (
            "_initial_preview_timer", "_preview_timer", "_edit_preview_timer",
            "_transform_preview_timer", "_advanced_preview_timer",
            "_advanced_preview_publish_timer", "_advanced_seek_timer",
            "_autosave_timer", "_visual_update_timer", "_recognition_runtime_timer",
            "_reverse_timer", "_style_debounce_timer",
        ):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()
        for timer in tuple(getattr(self, "_ai_variant_motion_timers", {}).values()):
            timer.stop()
            # Each preview owns a fresh page child. Stopping it leaves the
            # timeout closure alive until the entire workbench is destroyed.
            timer.deleteLater()
        self._ai_variant_motion_timers.clear()
        self._advanced_prefetch_queue.clear()
        self._advanced_prefetch_running = False
        self._pending_suggestion = None
        self._ai_request_active = False
        self._ai_cancel_event = None
        self._stop_current_cue_loop('project_closed')
        self._audio_playback_graph = AudioPlaybackGraph()
        self._audio_playback_decision = self._audio_playback_graph.last_decision
        t_timers = perf_counter()
        if hasattr(self, "video_compositor"):
            # 关闭链分段计时：返回主页楔死类问题（2026-09-07 用户实录）从
            # trace 直接看到卡在哪一段，不再靠复现猜。
            players = len(getattr(self.video_compositor, "_players", {}) or {})
            self.video_compositor.clear()
            self.video_compositor.suspend()
            GLOBAL_STUDIO_TRACE.emit(
                "PROJECT_CLOSE_STEP",
                {
                    "step": "compositor_clear",
                    "players": players,
                    "duration_ms": round((perf_counter() - t_timers) * 1000, 1),
                },
            )
        t_compositor = perf_counter()
        if hasattr(self, "video"):
            self.video.unload_project_media()
            GLOBAL_STUDIO_TRACE.emit(
                "PROJECT_CLOSE_STEP",
                {
                    "step": "video_unload",
                    "duration_ms": round((perf_counter() - t_compositor) * 1000, 1),
                },
            )
        # 四十三轮：Qt 侧高级字幕画布也要清——只卸 mpv overlay 的话，画布
        # QLabel 里旧工程的最后一帧像素会浮在新工程视频上方（用户实录
        # "上一个工程的字幕卡在上面但字幕没显示"）。
        advanced = getattr(self, "advanced_cue_overlay", None)
        if advanced is not None:
            try:
                advanced.hide()
                advanced.clear()
            except RuntimeError:
                pass
        # Retire project-bound drag previews; content-addressed LIVE QImages
        # can survive navigation within their adaptive memory budget.
        timing = getattr(self, "_cue_timing_preview", None)
        if timing is not None:
            timing.release()
        from ..rendering.live_layer_cache import GLOBAL_LIVE_LAYER_CACHE
        # Keys cover every static pixel input and entries own QImages only.
        # Keep valuable rasters for a return; pressure still trims the budget.
        GLOBAL_LIVE_LAYER_CACHE.trim()
        self._preview_path = None
        # Preview path caches are keyed by project identity; do not keep the
        # closed project alive while the hub is showing.
        self._preview_path_project = None
        self.project = None
        if parked_project is not None and os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1':
            from ..projects.unified_document import release
            release(parked_project, wait=False)
        if getattr(self, "_rough_cut_seam_session", None):
            self._stop_rough_cut_seam_preview()
        if keep_clean:
            from ..projects.project_read_cache import park
            park(previous_path, parked_project, parked_store, parked_consistency)
        # Unload can emit synchronous callbacks while the old project is still
        # assigned. Fence LIVE jobs after those callbacks too.
        self._advanced_live_render_generation = getattr(self, "_advanced_live_render_generation", 0) + 1
        self._advanced_live_inflight_key = ""
        # Video unload emits advisory playback-state changes. Fence audio only
        # after those callbacks and after project ownership is cleared, so no
        # late old-project synchronize call can overwrite the SILENT request.
        if hasattr(self, "audio_engine"):
            self.audio_engine.unload()
            self._silent_preview_selected=False
            if hasattr(self, 'audio_status_banner'):self.audio_status_banner.hide()
            dialog=getattr(self,'_audio_failure_dialog',None)
            if dialog is not None:dialog.reject()
        # 2026-09-06：mix_all 混音池（第 2+ 叠加层音频引擎）随工程一起关停。
        if hasattr(self, "_silence_mix_audio_engines"):
            self._silence_mix_audio_engines()
        from ..projects.persistence_queue import retire_autosave_session
        retire_autosave_session(self)
        generation = self.session.close(reason)
        if parked_project is not None:
            # The page property already cleared session.project. A parked copy
            # or a late callback may still keep the old weak reservation alive.
            from ..projects.project_disk import release_open
            release_open(parked_project)
        GLOBAL_STUDIO_TRACE.emit(
            "PROJECT_CLOSE_STEP",
            {
                "step": "done",
                "reason": str(reason or ""),
                "duration_ms": round((perf_counter() - close_t0) * 1000, 1),
            },
        )
        self._studio_trace(
            "PROJECT_SESSION_CLOSED",
            reason=str(reason or ""),
            project_path=previous_path,
            session_generation=generation,
            audio_generation=(
                int(self.audio_engine.telemetry_snapshot().get("session_generation") or 0)
                if hasattr(self, "audio_engine") else 0
            ),
        )
        return generation

    def _sync_navigation_chrome(self) -> None:
        hub = getattr(self, "_project_view_state", "hub") == "hub" or self.project is None
        export = getattr(self, "export_workspace", None)
        export_open = export is not None and export.isVisible()
        if hasattr(self, "studio_back_button"):
            if export_open:
                self.studio_back_button.setVisible(True)
                bind_text(self.studio_back_button, "返回兔白字幕", property="toolTip")
            elif hub:
                self.studio_back_button.setVisible(False)
            else:
                self.studio_back_button.setVisible(True)
                bind_text(self.studio_back_button, "返回工程库", property="toolTip")
        if hasattr(self, "studio_home_button"):
            bind_text(self.studio_home_button, "返回字幕识别", property="toolTip")
        if hasattr(self, "studio_library_button"):
            bind_text(self.studio_library_button, "兔白字幕工程库", property="toolTip")
            self.studio_library_button.setChecked(
                bool(hub and not export_open)
            ) if hasattr(self.studio_library_button, "setChecked") else None
        # 2026-09-06（用户四图反馈·图一）：双语/剪辑助手只在工程打开后的编辑态显示，
        # 主页（hub）右上角不再出现这两个按钮。双语按钮若已被收进 overflow 菜单
        # （_studio_toolbar_overflow_widgets，常驻隐藏），此处不得把它重新显示回工具栏。
        editing = bool(not hub and not export_open)
        overflow = set(
            id(widget) for widget in getattr(self, "_studio_toolbar_overflow_widgets", ())
        )
        if hasattr(self, "studio_clip_assistant_button"):
            self.studio_clip_assistant_button.setVisible(editing and id(self.studio_clip_assistant_button) not in overflow)
        toggle = getattr(self, "bilingual_toggle_button", None)
        if toggle is not None and id(toggle) not in overflow:
            toggle.setVisible(editing)
        self._fit_studio_toolbar(editing, hub)

    def _fit_studio_toolbar(self, editing: bool, hub: bool = False) -> None:
        """Move less used commands into ⋯ until the toolbar fits (2026-10-18).

        User: a long project name ran under the home / library icons. A fixed
        1480 px threshold no longer matched a bar that needs ~1930 px with every
        command shown, so Qt squeezed widgets onto each other. Commands now
        leave the bar one by one (``_studio_toolbar_collapse_order``) while its
        minimum width exceeds the page; the save status goes last. The name
        itself elides.
        """
        bar = getattr(self, "studio_toolbar", None)
        order = tuple(getattr(self, "_studio_toolbar_collapse_order", ()))
        switch = getattr(self, 'workspace_modes', None)
        if switch is not None:
            switch.setVisible(editing)
            switch.fit(self.width())
            simple = editing and switch.minimal
            self.output_add_button.setVisible(not hub and not simple)
            if simple:
                # Hidden by the mode, not by lack of room. Resizing and the
                # return pass must never put these back on the main bar.
                optional = {self.object_mask_button, self.audio_process_button}
                for widget in optional:
                    widget.hide()
                order = tuple(widget for widget in order if widget not in optional)
        # The preset switch stays on the bar. Its full menu is the first
        # entry in overflow, so keep the mask command, or audio in its own
        # layout, available for editing as long as there is room.
        audio = getattr(self, 'audio_process_button', None)
        owner = getattr(self, 'panel_layout', None)
        if editing and audio in order and owner is not None and owner.store.active == 'audio':
            order = tuple(button for button in order if button is not audio)
            order = (*order, audio)
        fallbacks = []
        if editing:
            for name in ('bilingual_toggle_button', 'studio_export_button'):
                fallback = getattr(self, name, None)
                if fallback is not None and fallback not in order:
                    fallback.setVisible(True)
                    fallbacks.append(fallback)
        save_state = getattr(self, "save_state", None)
        collapsed = []
        self._studio_toolbar_collapsed = collapsed
        compact = set(getattr(self, "_studio_compact_commands", ()))
        hub_commands = set(getattr(self, "_studio_hub_commands", ()))
        for widget in order:
            # Outside the editor the old rule stays: the compact commands are
            # editor-only, the rest follow the Hub header (hidden in the Hub,
            # except the few the Hub also offers, such as 回报问题).
            widget.setVisible(editing or (widget not in compact and (not hub or widget in hub_commands)))
        if save_state is not None:
            save_state.setVisible(True)
        if bar is None or hub:
            return
        layout = bar.layout()
        available = self.width()

        def tidy_dividers():
            # A group whose commands all left would leave its dividers side by side.
            items = [layout.itemAt(index).widget() for index in range(layout.count())]
            dividers = [w for w in items if w is not None and w.objectName() == "toolbarDivider"]
            for divider in dividers:
                divider.setVisible(True)
            previous_content = False
            last_shown = None
            for widget in items:
                if widget is None:
                    continue
                if widget in dividers:
                    keep = previous_content
                    widget.setVisible(keep)
                    if keep:
                        last_shown = widget
                    previous_content = False
                elif not widget.isHidden():
                    previous_content = True
                    last_shown = None
            if last_shown is not None:
                last_shown.setVisible(False)

        def needed():
            tidy_dividers()
            # 2026-10-23: commands sit in tracks (design B); a track's cached
            # hint would keep the width of the old texts or of hidden commands.
            for track in getattr(self, "_studio_toolbar_tracks", ()):
                track.layout().invalidate()
                track.updateGeometry()
            layout.invalidate()
            return layout.minimumSize().width()

        # Export shares the editor's header. Fit its visible commands too,
        # without offering already hidden editor tools in the overflow menu.
        for widget in order:
            if widget.isHidden():
                continue
            if needed() <= available:
                break
            widget.setVisible(False)
            collapsed.append(widget)
        # 回报问题 (2026-10-21) leaves early so 字幕列表 keeps the room, but comes
        # back when the commands that did have to go left enough for it. Judged
        # on the width left after the pass, with a few pixels to spare, so
        # dragging the window edge across the limit does not make it flicker.
        returning = set(getattr(self, "_studio_toolbar_return_commands", ()))
        for widget in [w for w in collapsed if w in returning]:
            widget.setVisible(True)
            if needed() + 8 <= available:
                collapsed.remove(widget)
            else:
                widget.setVisible(False)
        if save_state is not None and needed() > available:
            save_state.setVisible(False)
        # After exhausting the old choices a portrait window can still
        # clip the render button. Leave both routes accessible under ⋯.
        for widget in fallbacks:
            if needed() <= available:
                break
            widget.setVisible(False)
            # Export and bilingual controls are the last to leave. Promote
            # them ahead of the less frequent view commands in the menu.
            collapsed.insert(0, widget)

    def dragEnterEvent(self, event) -> None:
        from .studio_source_monitor import read_media_part
        if read_media_part(event.mimeData()) is not None:
            # A media-pool source (2026-10-25): accepted lane by lane in dragMoveEvent.
            event.acceptProposedAction()
            return
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        if any(path.suffix.lower() in STUDIO_MEDIA_SUFFIXES | {PROJECT_SUFFIX, ".srt", ".ass", ".xml"} for path in paths):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        from .studio_source_monitor import media_part_drag_move
        if not media_part_drag_move(self, event):
            super().dragMoveEvent(event)

    def dragLeaveEvent(self, event) -> None:
        self.timeline.set_media_drop_preview(None)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        from .studio_source_monitor import media_part_drop
        if media_part_drop(self, event):
            return
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()]
        projects = [path for path in paths if path.suffix.lower() == PROJECT_SUFFIX]
        media = [path for path in paths if path.suffix.lower() in STUDIO_MEDIA_SUFFIXES]
        pool = getattr(self, 'media_pool_panel', None)
        if media and pool is not None and pool.isVisible() and pool.rect().contains(
                pool.mapFrom(self, event.position().toPoint())):
            pool.import_paths(media)
            event.acceptProposedAction()
            return
        subtitles = [path for path in paths if path.suffix.lower() in {".srt", ".ass"}]
        # A danmaku XML dropped with (or after) the recording is an explicit choice.
        danmaku = [path for path in paths if path.suffix.lower() == ".xml"]
        self._pending_drop_xml = str(danmaku[0]) if danmaku and media else ""
        if danmaku and not media and not projects and self.project is not None:
            self._import_danmaku_xml(str(danmaku[0]))
        if projects:
            self.open_project(projects[0], on_ready=(lambda: self._import_subtitle_files(subtitles)) if subtitles else None)
        elif media:
            if self.project is not None:
                if self._timeline_is_blank_for_first_media():
                    # 空工程的第一次主媒体：无论拖到窗口哪里都从 0 开始（用户
                    # 只是"把文件丢进来"，落点 x 换算成 4.4s/8.6s 起点是误伤，
                    # 2026-09-20 未命名工程17 实录 REBIND project_ms=4457）。
                    self._begin_media_drop(media, 0, subtitle_paths=subtitles)
                else:
                    point = self.timeline.mapFrom(self, event.position().toPoint())
                    inside = self.timeline.rect().contains(point) and point.x() >= self.timeline.TRACK_HEADER_WIDTH
                    position = self.timeline._x_to_time(point.x()) if inside else self.timeline.playhead_ms
                    track = self.timeline._video_track_at(point) if inside else ""
                    self._begin_media_drop(media, max(0, position), track or "", subtitle_paths=subtitles)
            else:
                self.project_controller.create_blank_project(on_ready=lambda: self._begin_media_drop(media, 0, subtitle_paths=subtitles))
        if subtitles and not media and not projects:
            if self.project is None:
                self.project_controller.create_blank_project(on_ready=lambda: self._import_subtitle_files(subtitles))
            else:
                self._import_subtitle_files(subtitles)
        event.acceptProposedAction()

    def _timeline_is_blank_for_first_media(self) -> bool:
        """True 当工程还没有任何媒体池资产与视频片段（首条主媒体判定）。"""
        project = self.project
        if project is None:
            return False
        return not getattr(project, "media_pool", None) and not any(
            getattr(track, "clips", None) for track in getattr(project, "video_tracks", ())
        )

    def open_project(
        self,
        path: str | os.PathLike[str],
        *,
        skip_dirty_guard: bool = False,
        on_ready=None,
        expected_result_ref=None,
    ) -> None:
        if os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1':
            from .unified_open import prepare_open
            path = prepare_open(self, path)
            if path is None:
                return
        return self.project_controller.open_project_entry(path,single_shot_fn=QTimer.singleShot,
            skip_dirty_guard=skip_dirty_guard,on_ready=on_ready,expected_result_ref=expected_result_ref)

    def _recovery_choice(self, candidate: Path) -> str:
        return self.project_controller._recovery_choice(candidate)

    def _resolve_project_recovery(
        self, project_path: Path, official: SubtitleProject
    ) -> tuple[SubtitleProject, bool]:
        return self.project_controller._resolve_project_recovery(
            project_path, official, single_shot_fn=QTimer.singleShot
        )
