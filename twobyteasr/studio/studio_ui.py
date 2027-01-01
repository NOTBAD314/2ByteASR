"""Subtitle Studio page: video, current cue editor, and waveform timeline."""

from __future__ import annotations

from twobyteasr.projects.document_read import read_cues, root_of

from ..diagnostics.navigation_timing import timed as navigation_timed
from ..diagnostics.studio_events import observed

import os
import json
import copy
import queue
import sys
import threading
import time
import uuid
import weakref
from collections import deque
from collections.abc import Mapping
from datetime import datetime
from functools import cached_property
from time import perf_counter
from pathlib import Path


def _queue_ai_provider_refresh(page):
    """Keep MCP navigation from starting an unrelated provider request."""
    owner = page.window()
    suppressed = bool(getattr(page, '_mcp_project_handoff', None)
                      or getattr(owner, '_mcp_studio_probe_suppressed', None))
    QTimer.singleShot(0, lambda: page._reload_ai_provider_selection(probe=not suppressed))


from ..design.themed_icons import install_themed_icon
from ..design.app_events import listen as listen_app_events, unlisten as unlisten_app_events
from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QPoint,
    QPropertyAnimation,
    QRect,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QCursor,
    QImage,
    QKeySequence,
    QKeyEvent,
    QMouseEvent,
    QPixmap,
    QShortcut,
    QUndoStack,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit, QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..rendering.ass_compile_actor import AssCompileActor
from ..playback.audio_playback_graph import AudioPlaybackGraph
from ..rendering.advanced_preview import (
    AdvancedPreviewCache,
    AdvancedPreviewPhase,
    AdvancedPreviewStateMachine,
)
from ..storage.runtime_cache import GLOBAL_RUNTIME_CACHE
from ..diagnostics.runtime_trace import GLOBAL_STUDIO_TRACE
from ..system.resource_governor import GLOBAL_RESOURCE_GOVERNOR
from ..providers.provider_service import GLOBAL_PROVIDER_SERVICE
from ..providers.provider_registry import GLOBAL_PROVIDER_REGISTRY

from ..i18n import bind_text, tr, user_text


def provider_for_stage(settings, stage):
    """Compatibility seam; Studio shares the application ProviderRegistry."""
    return GLOBAL_PROVIDER_REGISTRY.client(stage=stage, settings=settings)
from ..glossary.glossary_learning import GlossaryLearningStore
from ..app.teach_hints import TeachHintStore
from ..i18n import current_language, translate
from ..timeline.studio_commands import (
    MutationOrigin,
    cue_by_id,
)
from ..timeline.studio_timing import (
    CueSelectionModel,
    loop_region,
)
from ..timeline.selection_scope import (
    SelectionLatencyTrace,
    SelectionScope,
)
from ..timeline.studio_edit_sequence import (
    sequence_of,
    timeline_duration_ms,
)
from ..timeline.studio_edit_commands import delete_video_segments_command
from ..timeline.studio_sequence_mapper import timeline_to_source
from ..caption_design.studio_ai import (
    AIDesignSuggestion,
    StudioSuggestion,
)
from ..projects.studio_project import (
    StudioCue,
    SubtitleProject,
    save_autosave,
    save_autosave_revision,
    save_project,
    studio_settings_path,
)
from ..projects.studio_revisions import StudioRevisionStore
from ..caption_style.style_recipe import VisualStyleRecipe, route_recipe
from ..rendering.visual_runtime import (
    VisualOwner,
    VisualOwnershipStateMachine,
)
from ..design.studio_theme import (
    build_studio_qss,
    create_studio_menu,
    studio_message_box,
)
from ..design.ui_theme import theme_definition
from .studio_widgets import ScrubDoubleSpinBox, ScrubSpinBox
from ..subtitle_rules.studio_review import cached_qc_result
from ..subtitle_rules.studio_qc import (
    QCSeverity,
    SubtitleQCEngine,
)
from ..caption_style.font_system import system_font_inventory
from ..media.media_service import GLOBAL_MEDIA_SERVICE
from ..projects.autosave_deadline import AutosaveDeadline


from ..design.studio_theme import STUDIO_COMMANDS
from .studio_helpers import (
    _format_ms,
    format_timeline_timecode,
    parse_timeline_timecode,
    media_relink_warning,
    probe_media_identity,
    render_style_sample,
)
from .studio_hub import StudioHubMixin
from .studio_sentence_refine_ui import StudioSentenceRefineMixin
from .studio_cue_controller import StudioCueController
from ..projects.studio_project_controller import StudioProjectController
from .review_player import bring_home, close_desk
from .studio_review_ui import StudioReviewMixin
from .listen_check_ui import StudioListenCheckMixin
from ..projects.studio_session import StudioSession
from ..caption_style.studio_style_controller import StudioStyleController

# Feature-domain flow mixins (Phase B of the studio_ui.py breakup).
from .studio_advanced_flow import StudioAdvancedFlowMixin
from .studio_ai_flow import StudioAIFlowMixin
from .studio_ass_flow import StudioAssFlowMixin
from .studio_canvas_edit import StudioCanvasEditMixin
from .studio_edit_assembly import StudioEditAssemblyMixin
from .studio_media_flow import StudioMediaFlowMixin
from .studio_playback_flow import StudioPlaybackFlowMixin
from .subtitle_navigation import StudioSubtitleNavigationMixin
from .studio_project_flow import StudioProjectFlowMixin
from ..caption_style.studio_style_panel import StudioStylePanelMixin
from .studio_video_flow import StudioVideoFlowMixin

# Split-out Studio widget modules (Phase A of the studio_ui.py breakup).
# Several names below are re-exports kept for tests/scripts that still import
# them from twobyteasr.studio.studio_ui; they are not used by this module directly.
from .studio_cards import _SubtitleEditCardEditor
from .studio_cue_table import (
    CueBadgeDelegate,
    CueIndexDelegate,
    CueTableModel,
    _cue_explicitly_confirmed,
    _cue_review_level,
    _cue_status,
    _speaker_color,
    _speaker_name,
)
from ..caption_style.studio_fill_editors import FillEditorDialog
from ..caption_style.studio_font_combo import LazyFontComboBox
from ..rendering.studio_live_canvas import (
    AdvancedLiveCanvas,
    _count_stroke_pixels,
)
from ..caption_style.studio_motion_browser import MotionBrowserDialog
from .studio_position_overlay import SubtitlePositionOverlay
from .studio_shortcuts import ShortcutSettingsDialog, _StudioNativeKeyFilter
from .studio_speaker_manager import SpeakerManagerDialog
from ..caption_style.studio_style_widgets import StylePropertyRow
from .studio_timeline import WaveformTimeline, adaptive_timeline_ticks
from .studio_video_canvas import MpvCanvas
from .studio_widgets import ScrubDoubleSpinBox, ScrubSpinBox, _icon, _icon_label, _time_spinbox


_ORIGINAL_SAVE_AUTOSAVE = save_autosave
HISTORY_SHORTENING_DELAY_MS = 3000        # after the project's own first frames
SAVE_WARM_UP_DELAY_MS = 800               # the same, for the process that writes out a save
FRESH_HISTORY_DELAY_MS = 700              # after an edit
# Geometry events the page filter acts on only for the video, the tool drawer
# and the window (2026-10-22: a divider step moves/resizes ~200 widgets).
_MOVE_OR_RESIZE = frozenset({QEvent.Type.Move, QEvent.Type.Resize})
_GEOMETRY_EVENT_TYPES = frozenset({
    QEvent.Type.Move,
    QEvent.Type.Resize,
    QEvent.Type.Show,
    QEvent.Type.DevicePixelRatioChange,
})


def _no_change():
    """A do-nothing stand-in for ``design.transitions.content_change`` when nothing changes."""
    from contextlib import nullcontext
    return nullcontext()


# (path, mtime_ns, size) -> studio preferences of studio_settings_path().
_STUDIO_PREFERENCES_CACHE: dict[str, tuple] = {}


def __getattr__(name):
    """Keep the public class alias for extensions without opening the export UI at startup."""
    if name == "StudioExportWorkspace":
        from ..exports.studio_export_ui import StudioExportWorkspace
        globals()[name] = StudioExportWorkspace
        return StudioExportWorkspace
    raise AttributeError(name)


class SubtitleStudioPage(
    StudioHubMixin,
    StudioSentenceRefineMixin,
    StudioReviewMixin,
    StudioListenCheckMixin,
    StudioProjectFlowMixin,
    StudioMediaFlowMixin,
    StudioStylePanelMixin,
    StudioCanvasEditMixin,
    StudioVideoFlowMixin,
    StudioEditAssemblyMixin,
    StudioAssFlowMixin,
    StudioPlaybackFlowMixin,
    StudioSubtitleNavigationMixin,
    StudioAIFlowMixin,
    StudioAdvancedFlowMixin,
    QWidget,
):

    # 2026-12-06: the 60 Hz playback path asks for these optional states with
    # getattr(..., default) ~60 times a frame. On a Qt object a miss falls
    # into Shiboken's slow lookup (~12 us each). Class defaults equal to the
    # getattr defaults make every read a plain hit; behaviour is unchanged
    # (no hasattr / __dict__ / delattr use of these names anywhere).
    _caption_seek_preparation = None
    _closing_project = False
    _caption_scene = None
    _subtitle_transform_handoff_cue_id = ""
    _subtitle_navigation_target = None
    _explicit_project_seek = False
    _project_gain_preview = None
    _cut_preview = None
    _silent_preview_selected = False
    _dispatching_project_seek = False
    _loading_project_media = False
    _defer_next_video_position_follow = False
    _highlight_preview = None
    _rough_cut_seam_session = None
    _timeline_scrub_active = False
    _caption_waiting_observation = None
    _caption_draft = None
    _selection_geometry = None
    # Asked for on every edit, set only when used. Without a value here each question costs 50 us:
    # for a name it does not know, Qt looks through every signal and slot of the page.
    _readiness = _canvas_editor = _list_inline_editor = _shortcut_settings_panel = object_masks = None
    _gain_preview_values = _clip_gain_preview = _mix_audio_engines = _published_seek = None
    _caption_layer_geometry = _inserted_selection_target = _pending_review_start = _picked_tool_page = None
    _cut_locks = _cut_done = _rough_cut_request = _caption_split_session = _after_caption_paint = None
    chinese_script_button = None
    _studio_ime_composing = _caption_following = _jump_pending = _highlight_seeking = False
    _pushing_rough_cut = _style_application_busy = _syncing_layer_from_table = _review_fast_select = False
    _text_input_in_progress = _recognition_running = _defer_clip_edit_seek = _shortcut_is_repeat = False
    _selected_video_offset = _caption_transform_preview_serial = 0
    _shuttle_speed = 1.0
    _active_key_group = 'position'
    _caption_transform_preview = {}             # replaced, never written to

    # Optional presentation observers never own the timeline or its clock.
    navigation_preview = Signal(int, str)
    workspace_built = Signal()
    workspace_build_progress = Signal(str)
    workspace_build_failed = Signal(str)
    manual_save_finished = Signal()
    return_requested = Signal()
    glossary_proofread_requested = Signal()

    recognition_requested = Signal(str, str, str)

    # 四十二轮：后台识别的取消入口（左侧字幕列表状态芯片）。
    recognition_cancel_requested = Signal()

    # 四十三轮：查看详细进度（跳主页识别进度页，可返回 Studio）。
    recognition_detail_requested = Signal()

    cover_ready_signal = Signal(str, str)
    library_records_ready_signal = Signal(object, int)
    library_presence_ready_signal = Signal(object, int)
    # 2026-09-18 III：工程库封面后台解码完成（worker 线程发 QImage，GUI 转 QPixmap）
    library_cover_ready_signal = Signal(str, int, int, QImage)

    waveform_ready_signal = Signal(int, str, str, object)

    waveform_progress_signal = Signal(int, str, str)

    waveform_failed_signal = Signal(int, str, str)

    startup_milestone_signal = Signal(str, object)

    media_ingest_ready_signal = Signal(object)

    # project_id, DanmakuDiscovery — same-name XML search finished (worker).
    danmaku_discovery_signal = Signal(str, object)

    project_media_probe_ready_signal = Signal(int, str, object)

    ai_ready_signal = Signal(object)

    ai_web_theme_signal = Signal(int, str, object)

    ai_refine_signal = Signal(int, object)

    ai_web_adjust_signal = Signal(int, object, object)

    ai_stream_line_signal = Signal(int, str)

    ai_failed_signal = Signal(str)

    ai_stage_signal = Signal(int, str)

    ai_provider_probe_signal = Signal(int, str, str, object)
    ai_provider_progress_signal = Signal(int, str)

    ai_revision_signal = Signal(int, int, object, object, str)

    ai_revision_failed_signal = Signal(int, str)

    reasr_ready_signal = Signal(object)

    reasr_failed_signal = Signal(str)
    subtitle_task_signal = Signal(object)

    ass_ready_signal = Signal(int, str)

    ass_failed_signal = Signal(int, str)

    autosave_ready_signal = Signal(int)

    autosave_failed_signal = Signal(int, str)

    advanced_preview_ready_signal = Signal(object, int, str, bool)

    advanced_preview_failed_signal = Signal(object, int, str)

    ai_variant_preview_ready_signal = Signal(int, int, str, bool)

    close_ready_signal = Signal(object)

    def _retire_project_panels(self):
        watcher = getattr(self, '_lyrics_watcher', None)
        if watcher is not None:
            self._lyrics_watcher = None
            paths = watcher.directories()
            if paths:
                watcher.removePaths(paths)
            watcher.deleteLater()
        # Scope keys contain the document and its caption membership.
        # Hidden layers may never be queried again after a project switch.
        scopes = getattr(self, '_presentation_scopes', None)
        if scopes is not None:
            scopes.clear()
        # Timers belong to this document, even when the next one reuses a cue ID.
        self._published_style_overlay = self._pending_selection_overlay = None
        timer = getattr(self, '_overlay_selection_timer', None)
        if timer is not None:
            timer.stop()
        for name in ('_style_selection_refresh', '_motion_selection_refresh', '_appearance_selection_refresh'):
            refresh = getattr(self, name, None)
            if refresh is not None:
                refresh.timer.stop()
                refresh.pending = False
        # A hidden editor may not see a new selection for the entire next
        # session. Drop only the retired document's completed bindings. Do
        # not commit, cancel or clear a pending translation or style edit.
        editor = getattr(self, 'translation_text', None)
        binding = getattr(editor, 'binding', None)
        if (binding and binding[0] is self.project and not editor.dirty
                and not editor.composing and not editor.loading):
            editor.binding = None
        style = getattr(self, 'style_controller', None)
        baseline = getattr(style, '_control_baseline', None)
        if (baseline and baseline.get('project') is self.project
                and not baseline.get('edited_fields') and style._edit_draft is None):
            style._control_baseline = None
        # Hidden panels may never receive another selection or undo signal.
        for name in ("code_card", "caption_check"):
            card = getattr(self, name, None)
            if card is not None:
                card.retire_project()
        timer = getattr(self, "_finish_edit_timer", None)
        if timer is not None:
            timer.stop()
        self._finish_edit_owner = self._finish_panel_owner = None
        # These are refresh markers, not owners of the last inspected film.
        self._canvas_background_project = self._chapter_bar_project = None
        self._transition_defaults_project = None
        pool = getattr(self, "media_pool_panel", None)
        if pool is not None:
            pool.retire_project()
        pictures = getattr(self, "_nested_pictures", None)
        if pictures is not None:
            pictures.retire_project()
        # Do not access the lazy highlight_panel property on the way out.
        panel = getattr(self, "_highlight_surface", None)
        if panel is not None:
            panel.retire_project()

    def _detach_project_observers(self):
        """Disconnect only this page's bindings. The caller drains the journal."""
        previous = self.session.runtime
        if previous is None:
            return None
        previous.unsubscribe(self._consume_state_delta)
        previous.unsubscribe(self._history_grew)
        timer = getattr(self, '_history_timer', None)
        if timer is not None:
            timer.stop()
        journal = getattr(self, '_timing_journal', None)
        if journal is not None:
            previous.unsubscribe(journal.consume)
            self._timing_journal = None
        ownership = getattr(self, '_caption_ownership', None)
        if ownership is not None:
            previous.unsubscribe(ownership.edited)
            ownership.bind(None)
        return journal

    @property
    def project(self) -> SubtitleProject | None:
        return self.session.project

    @project.setter
    def project(self, value: SubtitleProject | None) -> None:
        search = getattr(self, "_recording_search", None)
        if search is not None and value is not self.session.project:
            search.close()
        pending=getattr(self,'_after_caption_paint',None)
        if pending is not None and value is not self.session.project:pending.cancel()
        if getattr(self, '_caption_split_session', None) is not None and value is not self.session.project:
            self._cancel_bound_caption_editor(trigger='project_changed')
        clear=getattr(getattr(self,'video',None),'clear_caption_boundaries',None)
        if callable(clear):clear()
        if value is not self.session.project and self.session.project is not None:
            self._retire_project_panels()
        journal = self._detach_project_observers()
        if journal is not None:
            journal.close()
        meter = getattr(self, 'live_audio_meter', None)
        if meter is not None and value is not self.session.project and meter.project is self.session.project:
            meter.shutdown()
        heap = getattr(self, '_project_heap', None)
        if heap is not None and value is not self.session.project:
            heap.release()  # no deferred collection for a project that is gone
        for task in getattr(self, '_subtitle_tasks', {}).values():
            if task.ended is None and task.project is not value:
                self._cancel_subtitle_task(task.task_id)
                task.finish(cancelled=True)
        find_dialog = getattr(self, '_find_dialog', None)
        if find_dialog is not None and value is not self.session.project:
            find_dialog.retire_project()
        self.session.project = value
        # These QObjects are children of this page. close() alone kept one of
        # each alive per project switch, still holding the previous project.
        scene = getattr(self, '_caption_scene', None)
        if scene is not None:
            scene.close()
            scene.deleteLater()
            self._caption_scene = None
        cache = getattr(self, '_caption_playback_cache', None)
        if cache is not None:
            cache.close()
            worker = getattr(cache, 'worker_thread', lambda: None)()
            retired = [thread for thread in getattr(self, '_retired_caption_threads', ()) if thread.is_alive()]
            if worker is not None and worker.is_alive():
                retired.append(worker)
            self._retired_caption_threads = retired
            cache.deleteLater()
            self._caption_playback_cache = None
        pixels = getattr(self, '_caption_pixel_cache', None)
        if pixels is not None:
            pixels.close()
            pixels.deleteLater()
            self._caption_pixel_cache = None
        self.session.active_cue_id = ""
        self.session.active_cue_ids = frozenset()
        self.session.playhead_target_id = ''
        self.session.observed_playhead_target_id = None
        self.session.preferred_subtitle_speaker = ''
        self._active_video_preview_key = ""
        self._active_video_preview_track_id = ""
        self._active_video_preview_clip_id = ""
        self._active_video_preview_source_path = ""
        self._active_video_preview_asset_id = None
        self._active_video_preview_source_in_ms = 0
        self._active_video_preview_timeline_in_ms = 0
        self._video_composition_generation = 0
        self._active_video_preview_volume = None
        self._multitrack_composition_active = False
        # Audio-only projects have no decoded video frame for libass to paint
        # against.  Keep subtitle foreground promotion explicit so the same
        # Qt LIVE overlay can render the active cue while ProjectClock advances
        # from AudioEngine telemetry.
        self._audio_only_subtitle_active = False
        self._video_transform_preview_overrides: dict[str, dict[str, object]] = {}
        self._video_effects_preview_overrides: dict[str, dict[str, object]] = {}
        if value is None:
            self.session.runtime = None
            self._revision_store = None
            if hasattr(self, "_visual_ownership"):
                self._visual_ownership.commit(VisualOwner.NONE)
            overlay = getattr(self, "advanced_cue_overlay", None)
            if overlay is not None:
                overlay.hide()
            compositor = getattr(self, "video_compositor", None)
            if compositor is not None:
                compositor.clear()
            video = getattr(self, "video", None)
            if video is not None:
                video.set_native_subtitle_visible(False)
            # A hidden term badge otherwise learns of the detached project
            # only on another Show/LayoutRequest. Retire its pending read
            # timer and use its existing empty-project synchronization.
            badge = getattr(self, '_term_harvest', None)
            if badge is not None and badge.owner is not None:
                badge.debounce.stop()
                badge.sync()
            return
        from ..projects.studio_runtime_state import state_for

        runtime = state_for(value)
        runtime.subscribe(self._consume_state_delta)
        # 2026-10-22 (MFA plan step 5): manual timing edits appended to a journal outside the project.
        from ..projects.timing_journal import TimingJournal
        self._timing_journal = TimingJournal(value, lambda: self.project_path,
                                           frozen_cues=lambda rev: self._revision_store.journal_cues(rev))
        runtime.subscribe(self._timing_journal.consume)
        self.session.runtime = runtime
        from .caption_ownership import CaptionOwnership
        if getattr(self, '_caption_ownership', None) is None:
            self._caption_ownership = CaptionOwnership(self)
        self._caption_ownership.bind(value)
        runtime.subscribe(self._caption_ownership.edited)
        from ..projects.project_open_preparation import prepared
        preparation = prepared(value)
        self._revision_store = preparation[4] if preparation is not None else StudioRevisionStore(value, revision=runtime.revision)
        value.__dict__.pop('_prepared_open', None)
        recovery = getattr(self, "_draft_recovery", None)
        if recovery is not None:
            recovery.project_changed()
        if getattr(self, '_history_timer', None) is None:
            self._history_timer = QTimer(self)
            self._history_timer.setSingleShot(True)
            self._history_timer.timeout.connect(self._shorten_history)
        self._history_timer.start(HISTORY_SHORTENING_DELAY_MS)
        from ..system.resident_worker import warm_persistence_worker
        # Queued warmups must not pin every document during rapid switches.
        owner = weakref.ref(value)
        QTimer.singleShot(SAVE_WARM_UP_DELAY_MS, self,
                          lambda: self.project is not None and self.project is owner() and warm_persistence_worker())
        runtime.subscribe(self._history_grew)

    def _history_grew(self, _delta=None) -> None:
        if not self._history_timer.isActive():
            self._history_timer.start(FRESH_HISTORY_DELAY_MS)

    def _shorten_history(self) -> None:
        """Put the long steps of the edit history in their short form behind the scenes: those of a project
        saved before that form existed, and the cuts of this session before the next save asks for them."""
        from ..projects import history_compaction
        from ..projects.document_read import read_value
        from ..projects.studio_revisions import EDIT_JOURNAL_KEY
        project = self.project
        if project is None or getattr(self, '_close_requested', False):
            return
        running = getattr(self, '_history_shortening', None)      # never on the project: a thread cannot be copied
        if running is not None and running.is_alive():
            self._history_timer.start(FRESH_HISTORY_DELAY_MS)
            return
        page = weakref.ref(self)

        def alive():
            live = page()
            return live is not None and live.session.project is project and not getattr(live, '_close_requested', False)

        def finished(steps, before, after):
            from ..diagnostics.event_log import emit
            emit('project.history.shortened', result='completed', project_id=project.project_id,
                 steps=steps, bytes_before=before, bytes_after=after)
        self._history_shortening = history_compaction.start(
            read_value(project, 'studio_state', EDIT_JOURNAL_KEY), alive, finished)

    @observed('view.refresh', view=True)
    def _consume_state_delta(self, delta, *, _from_hidden=False) -> None:
        if delta.action_id == 'select_cue':
            from ..projects.studio_runtime_state import DirtyDomain
            selection = DirtyDomain.CUE_SELECTION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.TRANSFORM
            if delta.dirty == selection and delta.selection_after == self.selected_cue_id:
                pending = getattr(self, '_after_caption_paint', None)
                if pending is not None:
                    pending.advance(self.project, delta.revision)
                # StudioCueController already updated the selection and damaged the
                # affected rows. This event is for other session subscribers only.
                return
        cache = getattr(self, '_render_work_area', None)
        if cache is not None:
            from ..projects.studio_runtime_state import MEDIA_DOMAINS, SEQUENCE_DOMAINS, DirtyDomain
            if delta.dirty & (MEDIA_DOMAINS | SEQUENCE_DOMAINS | DirtyDomain.VIDEO_KEYFRAMES
                              | DirtyDomain.PROJECT_METADATA | DirtyDomain.ASSET_CATALOG):
                cache.edit(delta)
        self._dispatch_state_delta(delta, _from_hidden=_from_hidden)
        from ..projects.studio_runtime_state import is_media_relink
        if is_media_relink(delta):
            from .studio_media_availability import StudioMediaAvailability
            StudioMediaAvailability.reload_project_sources(self)

    def _dispatch_state_delta(self, delta, *, _from_hidden=False):
        from ..diagnostics.editor_diagnostics import measure
        geometry = getattr(self, '_caption_layer_geometry', None)
        if geometry is not None:
            geometry.note(delta)      # remembered caption layouts follow every committed change
        from ..projects.studio_runtime_state import CUE_DOMAINS, MEDIA_DOMAINS, DirtyDomain, state_for
        if (delta.action_id == 'object_mask' and getattr(getattr(self.video, 'object_masks', None), 'writing_guide', False)
                and not delta.dirty & ~(DirtyDomain.VIDEO_COMPOSITION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.AUTOSAVE)):
            # A selection with no effect edits only the mask overlay. Do not
            # rebind mpv, rebuild the media pool or reset transform controls.
            if self._revision_store is not None:
                self._revision_store.consume(delta)
            self.timeline.update()
            bind_text(self.save_state, '未保存')
            self._schedule_autosave()
            return
        if delta.touches(DirtyDomain.VIDEO_KEYFRAMES) and not delta.dirty & ~(DirtyDomain.VIDEO_KEYFRAMES | DirtyDomain.AUTOSAVE):
            if self._revision_store is not None:
                self._revision_store.consume(delta)
            bind_text(self.save_state, '未保存')
            self._schedule_autosave()
            self._schedule_keyframe_picture(delta)
            return
        media_changed = delta.touches(MEDIA_DOMAINS)
        if getattr(delta,'caption_revision',None) is not None and delta.local_caption_state and not media_changed:
            from .published_caption_edit import publish_fields
            publish_fields(self,delta)
            return
        if getattr(delta,'caption_revision',None) is not None and not delta.retained_razor:
            from .published_caption_edit import publish
            cut=getattr(self,'_cut_preview',None)
            self._resume_after_rolling_edit = bool(media_changed and hasattr(cut,'fence_edited_graph') and cut.fence_edited_graph(self.project))
            publish(self,delta)
            return
        if delta.retained_razor:
            if self._revision_store is not None:
                self._revision_store.consume(delta)
            # This callback is executing on the runtime that just committed
            # the splice. The command has already checked its canonical cues.
            runtime = self.project._studio_state_runtime
            tree=getattr(runtime,'_caption_tree',None)
            token = (id(tree if tree is not None else self.project.cues), runtime.language_source_revision - 1)
            changed = [seg for seg in delta.sequence_after.segments if seg.id in delta.affected_sequence_ids]
            span = (min(seg.timeline_in_ms for seg in changed), max(seg.timeline_out_ms for seg in changed)) if changed else None
            self.timeline.refresh_media_graph(unchanged_caption_token=token, runtime=runtime, retained_partition=span)
            # A proven partition keeps all samples, duration and clip properties.
            # Update inspector range labels outside the input event, once.
            project = self.project
            if not getattr(self, '_razor_panel_queued', False):
                self._razor_panel_queued = True
                def refresh_partition():
                    self._razor_panel_queued = False
                    if project is self.project:
                        self._refresh_edit_playback_state()
                        self._refresh_video_transform_panel()
                QTimer.singleShot(0, self, refresh_partition)
            bind_text(self.save_state, '未保存')
            self._schedule_autosave()
            return
        cut = getattr(self, '_cut_preview', None)
        hidden_text = (not _from_hidden and getattr(self, '_presentation_hidden', False)
                       and delta.touches(DirtyDomain.CUE_CONTENT))
        resume_rolling = (not hidden_text and media_changed and hasattr(cut, 'fence_edited_graph')
                          and cut.fence_edited_graph(self.project))
        with measure("REVISION_CAPTURE"):
            if self._revision_store is not None:
                if _from_hidden:
                    self._revision_store.materialize_render()
                else:
                    self._revision_store.consume(delta, prepare_render=not hidden_text)
        if hidden_text:
            from dataclasses import replace
            identity = (id(self.project), self.session.generation)
            previous = getattr(self, '_hidden_state_delta', None)
            if previous is not None and getattr(self, '_hidden_state_identity', None) == identity:
                delta = replace(delta, dirty=previous.dirty | delta.dirty,
                    affected_cue_ids=previous.affected_cue_ids | delta.affected_cue_ids,
                    affected_sequence_ids=previous.affected_sequence_ids | delta.affected_sequence_ids,
                    affected_ranges=tuple(dict.fromkeys((*previous.affected_ranges,*delta.affected_ranges))),
                    cue_replacement_complete=previous.cue_replacement_complete and delta.cue_replacement_complete,
                    selection_before=previous.selection_before)
            self._hidden_state_delta, self._hidden_state_identity = delta, identity
            if delta.touches(DirtyDomain.AUTOSAVE):
                self._schedule_autosave()
            return
        if delta.dirty and not delta.dirty & ~(DirtyDomain.ASSET_CATALOG | DirtyDomain.AUTOSAVE):
            if delta.touches(DirtyDomain.ASSET_CATALOG):self.media_pool_panel.refresh(self.project)
            if delta.touches(DirtyDomain.AUTOSAVE):self._schedule_autosave()
            return
        with measure("MODEL_TIMELINE_PREVIEW"):
            self.cue_controller.consume_state_delta(delta)
        if delta.touches(DirtyDomain.AUDIO_GAIN):
            self._refresh_audio_mix_only()
            self.timeline.update()

        if media_changed:
            if delta.touches(
                DirtyDomain.MEDIA_TIMING | DirtyDomain.VIDEO_COMPOSITION
            ):
                self._invalidate_video_composition_state(delta)
            if hasattr(self, "timeline"):
                runtime=self.project._studio_state_runtime
                caption_token = None
                if (delta.touches(DirtyDomain.SEQUENCE_STRUCTURE)
                        and not delta.touches(CUE_DOMAINS | DirtyDomain.PROJECT_METADATA)
                        and self.project.render_settings.get('_cue_domain') == 'timeline'):
                    from ..projects.document_read import read_records_only
                    caption_token = (id(read_records_only(self.project)), runtime.language_source_revision - 1)
                self.timeline.refresh_media_graph(unchanged_caption_token=caption_token,runtime=runtime)
                self._media_graph_refreshed = (id(self.project), delta.revision)
            if hasattr(self, "media_pool_panel"):
                panel = self.media_pool_panel
                if delta.touches(DirtyDomain.MEDIA_POOL | DirtyDomain.ASSET_CATALOG):
                    panel.refresh(self.project)
                else:
                    getattr(panel, 'refresh_edit', panel.refresh)(self.project)
            # A relink has its own rebind after this dispatch, at the current
            # timeline cursor. Do not load or seek the replacement twice.
            from ..projects.studio_runtime_state import is_media_relink
            relinking = is_media_relink(delta)
            if delta.touches(DirtyDomain.MEDIA_POOL) and not relinking and delta.action_id != "media_ingest_ready":
                self._generate_project_waveforms()
            if not relinking and hasattr(self, "video") and hasattr(self, "timeline"):
                # _sequence_changed has already bound the same committed graph.
                if not (delta.touches(DirtyDomain.SEQUENCE_STRUCTURE)
                        and delta.sequence_before is not None and delta.sequence_after is not None
                        and getattr(self, '_sequence_playback_revision', None) == (id(self.project), delta.revision)):
                    self._refresh_edit_playback_state()
                    if delta.touches(DirtyDomain.MEDIA_TIMING | DirtyDomain.AUDIO_TRACKS):
                        self._sync_timeline_duration_label(timeline_duration_ms(self.project))
                # Clip commands publish their resulting playhead after the
                # transaction. Resolving a preview here would bind the new
                # graph at the old position before that final update.
                if not getattr(self, '_defer_clip_edit_seek', False):
                    self._sync_multitrack_preview_at(int(self.timeline.playhead_ms))
            self._refresh_video_transform_panel()
        if resume_rolling:
            if getattr(self, '_defer_clip_edit_seek', False):
                self._resume_after_rolling_edit = True
            else:
                self.video.set_paused(False)

    def _schedule_keyframe_picture(self, delta):
        # Compare resolved pixels, excluding key times and curve metadata. A
        # diamond at the interpolated value needs no decode or player command.
        from ..timeline.video_keyframes import sampled_transform
        from ..timeline.clip_time_mapper import project_to_source
        change = delta.keyframe_change
        if change is None:
            return
        clip, previous = change
        stamp = project_to_source(clip, self.timeline.playhead_ms)
        # A changed camera or parent can affect a different visible layer.
        # The strokes of a paint layer are no transform: taking one back redraws the picture too.
        spatial = any(previous.get(key) is not clip.effects.get(key) for key in ('layer3d', 'camera3d', 'contentLayer'))
        if stamp is None and not spatial:
            return
        transform = None if spatial else sampled_transform(vars(clip.transform), clip.effects, stamp)
        if not spatial and sampled_transform(vars(clip.transform), previous, stamp) == transform:
            return
        key = clip.id, stamp, delta.revision if spatial else transform
        if getattr(self, '_keyframe_picture_key', None) == key:
            return
        self._keyframe_picture_key = key
        project = self.project
        def publish():
            if self.project is project and self._keyframe_picture_key == key:
                self._keyframe_picture_key = None
                self._sync_video_compositor(int(self.timeline.playhead_ms))
        QTimer.singleShot(0, self, publish)

    def _invalidate_video_composition_state(self, delta=None) -> None:
        """Force the next project-time sample to resolve and bind its base anew."""

        self._video_composition_generation = int(
            getattr(self, "_video_composition_generation", 0)
        ) + 1
        self._active_video_preview_key = ""
        self._active_video_preview_track_id = ""
        self._active_video_preview_clip_id = ""
        self._active_video_preview_source_path = ""
        self._active_video_preview_asset_id = None
        self._active_video_preview_source_in_ms = 0
        self._active_video_preview_timeline_in_ms = 0
        self._active_video_preview_volume = None
        self._active_mpv_audio_enabled = None
        self._studio_trace(
            "VIDEO_COMPOSITION_INVALIDATED",
            generation=self._video_composition_generation,
            dirty=int(getattr(delta, "dirty", 0) or 0),
            revision=int(getattr(delta, "revision", 0) or 0),
        )

    @property
    def project_path(self) -> Path | None:
        return self.session.project_path

    @project_path.setter
    def project_path(self, value: Path | None) -> None:
        self.session.project_path = value
        if value:
            QTimer.singleShot(0,self,lambda: self._watch_recognition_lyrics(value))

    def _watch_recognition_lyrics(self,path):
        project = self.project
        if not project or self.project_path != path or getattr(self, '_close_requested', False):
            return
        from ..projects.document_read import read_value
        mark = read_value(project,'generation_metadata','background_lyrics') or {}
        if mark.get('status') != 'pending':
            return
        from PySide6.QtCore import QFileSystemWatcher
        old = getattr(self,'_lyrics_watcher',None)
        if old is not None:
            old.deleteLater()
        watcher = self._lyrics_watcher = QFileSystemWatcher([str(Path(path).parent)],self)
        owner = weakref.ref(project)
        def refresh(*_):
            project = owner()
            if (project is None or self._lyrics_watcher is not watcher
                    or self.project is not project or self.project_path != path):
                return
            from ..recognition.background_lyrics import published,adopt,adopt_as_step
            from ..projects.unified_document import attached
            receipt = published(project,path)
            if not receipt:
                return
            if attached(project) is not None:
                stack = self.undo_stack
                if stack.recording or stack.macro_depth or stack.step is not None:
                    QTimer.singleShot(500, watcher, retry())  # not in the middle of a drag
                    return
                adopt_as_step(self,project,receipt)
            else:
                from ..projects.studio_runtime_state import state_for,DirtyDomain
                dirty = DirtyDomain.CUE_MODEL|DirtyDomain.PROJECT_METADATA|DirtyDomain.AUTOSAVE|DirtyDomain.NATIVE_SUBTITLE
                with state_for(project).transaction(project,action_id='background_lyrics',dirty=dirty,
                        generation_metadata_keys=('background_lyrics',)):
                    moved = adopt(project,receipt)
                if moved:
                    self._speaker_structure_changed()
            watcher.removePaths(watcher.directories()) if watcher.directories() else None
        # A self-referencing callback would retain the page even after Qt
        # disconnects the retired watcher. The signal owns the live callback.
        retry = weakref.ref(refresh)
        watcher.directoryChanged.connect(refresh)
        refresh()

    @property
    def selected_cue_id(self) -> str:
        return self.session.selected_cue_id

    @property
    def active_cue_id(self) -> str:
        return self.session.active_cue_id

    @property
    def active_cue_ids(self) -> frozenset[str]:
        return self.session.active_cue_ids

    @selected_cue_id.setter
    def selected_cue_id(self, value: str) -> None:
        self.session.choose(value)
        if not value:
            self._manual_selection_hold = False

    @property
    def _cue_lookup(self) -> dict[str, StudioCue]:
        return self.session._cue_lookup

    @_cue_lookup.setter
    def _cue_lookup(self, value: dict[str, StudioCue]) -> None:
        self.session._cue_lookup = value

    @property
    def undo_stack(self) -> QUndoStack:
        return self.session.undo_stack

    @undo_stack.setter
    def undo_stack(self, value: QUndoStack) -> None:
        self.session.undo_stack = value

    def _project_library_records(self):
        if (getattr(self, '_hub_seed_on_worker', False) and self._hub_scan_pending
                and threading.current_thread() is not threading.main_thread()):
            self._hub_seed_on_worker = False
            generation = self._hub_scan_active_generation
            seed = self._library_records_from_index()
            if seed:
                self._offer_library_names(seed, generation)
        return super()._project_library_records()

    @navigation_timed('studio.construct')
    def __init__(self, parent=None, *, deferred_build=False):
        # A native video descendant must be born in its final stack. Moving
        # the completed page from MainWindow to pages re-created its native
        # ancestry and cost ~1 s in the measured first-entry path.
        host = getattr(parent, 'pages', parent) if hasattr(parent, 'built_page') else parent
        super().__init__(host)
        # Filters on toolbar/viewport start during build_steps, before the
        # first library refresh. Containers are lifetime state, not a marker
        # that library content has been rendered.
        self._initialize_library_state()
        self._hub_seed_on_worker = deferred_build
        if deferred_build:
            self._hub_records_seeded = True
            self._hub_library_records = []
        from ..design.native_surfaces import isolate_native_children
        isolate_native_children()
        from ..system import resident_memory
        resident_memory.keep()
        from .gui_thread_handoff import GuiThreadHandoff
        self._gui_thread_handoff=GuiThreadHandoff()
        self.destroyed.connect(self._gui_thread_handoff.release)
        # GUI_STALL records (stack samples only while the GUI thread is stuck).
        from ..diagnostics.gui_stall_watchdog import install as _install_stall_watchdog
        _watchdog = _install_stall_watchdog(QApplication.instance())
        if _watchdog is not None:
            from .studio_performance import stall_context
            from ..diagnostics.gui_stall_watchdog import probe_embedded_windows
            page_ref = weakref.ref(self)

            def context():
                page = page_ref()
                return stall_context(page) if page is not None and not page._close_requested else {}

            def embedded_video():
                # Do not keep a page alive across a blocking native window probe.
                hwnd = int(getattr(getattr(page_ref(), 'video', None), '_embed_hwnd', 0) or 0)
                return probe_embedded_windows(hwnd)

            _watchdog.add_context('studio', context, owner=self)
            _watchdog.add_native_probe('embedded_video', embedded_video, owner=self)
        from ..playback.playback_gc_budget import PlaybackGcBudget, ProjectHeapPolicy
        self._playback_gc_budget = PlaybackGcBudget(self, busy=lambda: (
            bool(getattr(getattr(self,'_render_work_area',None),'running',False))
            or getattr(self, '_canvas_editor', None) is not None
            or self._native_keys_blocked()
            or QApplication.mouseButtons() != Qt.MouseButton.NoButton))
        self.destroyed.connect(self._playback_gc_budget.close)
        # Full collections wait while a project loads; the deferred one runs
        # when the page is idle (never while the pointer is down or media plays).
        self._project_heap = ProjectHeapPolicy(self, busy=lambda: (
            bool(getattr(getattr(self,'_render_work_area',None),'running',False))
            or getattr(self, '_canvas_editor', None) is not None
            or self._native_keys_blocked()
            or QApplication.mouseButtons() != Qt.MouseButton.NoButton
            or bool(getattr(getattr(self, 'video', None), '_buffered_play_pending', False))
            or bool(getattr(getattr(self, 'video', None), '_startup_play_requested', False))
            or not bool(getattr(getattr(self, 'video', None), '_paused', True))))
        self.destroyed.connect(self._project_heap.close)
        self.setObjectName("subtitleStudio")
        # 2026-11-18: the complete window sheet from the start, while nothing
        # is polished yet. With the shell placeholder every widget was
        # polished during the build and then unpolished and polished again by
        # one setStyleSheet on the finished tree (0.6-0.8 s in one step).
        from ..design.theme_scopes import apply_scope
        apply_scope(self)
        self.session = StudioSession()
        self.project_controller = StudioProjectController(self, self.session)
        self.cue_controller = StudioCueController(self, self.session)
        self.style_controller = StudioStyleController(self, self.session)
        self._caption_consumed_commit_key = None
        self._revision_store: StudioRevisionStore | None = None
        self._ass_actor: AssCompileActor | None = None
        self._ass_snapshot_ms: dict[int, float] = {}
        self.project: SubtitleProject | None = None
        self.project_path: Path | None = None
        self._project_view_state = "hub"
        self._project_opening_path = ""
        self._hub_toolbar_hidden: list[QWidget] = []
        self._hub_card_widgets: list[QToolButton] = []
        self.selected_cue_id = ""
        self.selection_model = CueSelectionModel()
        self._selection_latency = SelectionLatencyTrace()
        self._loop_enabled = False
        self._loop_region_ms: tuple[int, int] | None = None
        self._loop_cue_id = ''
        self._cue_loop_entered = False
        self._cue_lookup: dict[str, StudioCue] = {}
        self._subtitle_track_visibility: dict[str, bool] = {}
        self._manual_text_baselines: dict[str, str] = {}
        self._learning_store = GlossaryLearningStore()
        # 2026-11-18: no dictionary warm-up here. jieba/pypinyin hold the
        # interpreter lock for most of their load, so starting it while this
        # page builds froze the loading card for 0.3-0.9 s. StudioReadiness
        # warms them 1.5 s after a Chinese project is ready (_warm_text_analysis).
        # Evidence tokens recorded per cue (typing chains) so an undo can revert
        # exactly the evidence whose resulting text no longer holds.
        self._learning_evidence_tokens: dict[str, list[str]] = {}
        self._qc_engine = SubtitleQCEngine()
        self._qc_terminology = ()
        self._pending_qc_cue_ids: set[str] = set()
        self._qc_full_scan_pending = False
        self._teach_hints = TeachHintStore()
        self._teach_hints.prefetch()
        self._session_teach_hints: set[str] = set()
        from .history_drawer_ui import HistoryStack
        self.undo_stack = HistoryStack(self)
        self.undo_stack.setUndoLimit(500)
        self._updating_editor = False
        self._preview_path: Path | None = None
        self._ass_generation = 0
        self._ass_worker_running = False
        self._ass_profile: list[dict[str, object]] = []
        self._autosave_generation = 0
        self._autosave_session_id = uuid.uuid4().hex
        self._autosave_worker_running = False
        self._autosave_thread: threading.Thread | None = None
        self._autosave_write_lock = threading.Lock()
        from ..projects.editor_recovery import DraftRecovery
        self._draft_recovery = DraftRecovery(self)
        from ..projects.evidence_idle_check import EvidenceIdleCheck
        self._evidence_idle_check = EvidenceIdleCheck(self)
        self._autosave_profile: list[dict[str, object]] = []
        self._recovered_autosave_pending = False
        self.undo_stack.cleanChanged.connect(self._undo_returned_to_saved)
        self._autosave_deadline = AutosaveDeadline()
        self._last_autosave_at = ""
        self._waveform_generation = 0
        self._waveform_inflight: set[str] = set()
        self._waveform_inflight_lock = threading.Lock()
        self._waveform_threads: set[threading.Thread] = set()
        self._waveform_cancel_event = threading.Event()
        self._waveform_last_ready_media = ""
        self._waveform_last_progress_text = ""
        self._waveform_pending_media: list[str] = []
        self._media_ingest_generation = 0
        self._media_ingest_project_token = ""
        self._pending_media_path = ""
        self._pending_media_mode = "primary"
        self._media_ingest_state = "EMPTY"
        self._empty_playback_state = False
        self._active_video_preview_key = ""
        self._active_video_preview_track_id = ""
        self._active_video_preview_clip_id = ""
        self._active_video_preview_source_path = ""
        self._active_video_preview_asset_id = None
        self._active_video_preview_source_in_ms = 0
        self._active_video_preview_timeline_in_ms = 0
        self._active_video_preview_volume = None
        self._active_mpv_audio_enabled: bool | None = None
        self._audio_playback_graph = AudioPlaybackGraph()
        self._audio_playback_decision = self._audio_playback_graph.last_decision
        self._media_ingest_thread: threading.Thread | None = None
        self._project_probe_generation = 0
        self._project_probe_thread: threading.Thread | None = None
        self._pending_suggestion: StudioSuggestion | AIDesignSuggestion | None = None
        self._ai_request_active = False
        self._ai_request_generation = 0
        self._ai_provider_probe_generation = 0
        self._ai_provider_probe_cache: dict[str, tuple[float, str, str]] = {}
        self._ai_cancel_event: threading.Event | None = None
        self._ai_history: list[AIDesignSuggestion] = []
        self._ai_last_instruction = ""
        # One-round revision state (“微调设计”): per-slot previous versions
        # plus the active revision worker identity.
        self._ai_variant_revisions: dict[int, list[VisualStyleRecipe]] = {}
        self._ai_revision_active = False
        self._ai_revision_generation = 0
        self._ai_revision_cancel: threading.Event | None = None
        self._ai_variant_preview_generation = 0
        self._ai_variant_preview_labels: list[QLabel] = []
        self._ai_variant_preview_paths: list[str] = []
        self._ai_variant_preview_done: set[int] = set()
        self._ai_variant_animations: dict[int, QPropertyAnimation] = {}
        self._ai_variant_motion_timers: dict[int, QTimer] = {}
        self._pending_motion_replay_cue_id = ""
        self._motion_contract_dirty = False
        self._advanced_preview_generation = 0
        self._advanced_preview_cache = AdvancedPreviewCache()
        self._advanced_preview_state = AdvancedPreviewStateMachine()
        self._runtime_cache = GLOBAL_RUNTIME_CACHE
        self._resource_governor = GLOBAL_RESOURCE_GOVERNOR
        self._advanced_live_memory: dict[str, QPixmap] = {}
        self._advanced_live_memory_limit = 64
        self._advanced_canvas_source_kind = "none"
        # Ordered LRU of ready preview frames (write-through in publish path).
        self._advanced_frame_memory: dict[str, QPixmap] = {}
        self._advanced_frame_memory_limit = 24
        self._advanced_prefetch_queue: deque[tuple[object, ...]] = deque()
        self._advanced_prefetch_running = False
        # LIVE layer pre-render bookkeeping (current + next advanced cues).
        self._live_layer_prefetch_keys: set[str] = set()
        self._live_layer_prefetch_running = False
        self._advanced_render_lock = threading.Lock()
        self._advanced_preview_condition = threading.Condition()
        self._advanced_preview_pending_job: tuple[object, ...] | None = None
        self._advanced_preview_worker_running = False
        self._advanced_preview_worker_stopping = False
        self._advanced_preview_thread: threading.Thread | None = None
        self._advanced_preview_pending_payload: dict[str, object] | None = None
        self._advanced_preview_pending_force = False
        self._advanced_preview_expected_key = ""
        self._advanced_preview_snapshot = None
        self._advanced_ass_hidden: set[str] = set()
        self._visual_ownership = VisualOwnershipStateMachine()
        self._advanced_visual_owner_cue_id = ""
        self._advanced_active_cue_id = ""
        self._advanced_overlay_restore = False
        self._last_subtitle_visibility_trace: dict[str, object] = {}
        self._last_visibility_trace_signature: tuple[object, ...] = ()
        self._visibility_trace_ass_path = ""
        self._visibility_trace_ass_event_count = 0
        self._live_edit_text_overrides: dict[str, str] = {}
        self._live_transform_overrides: dict[str, dict[str, float]] = {}
        self._subtitle_transform_interactive = False
        self._copied_style_payload: dict[str, object] | None = None
        self._overlay_cue_id = ""
        self._review_mode = False
        self._scrub_active = False
        # Style is the first-run Studio tool; persisted projects may override it.
        self._last_context_tab = 1
        self._editor_field_visibility = {
            "speaker": False,
            "start": False,
            "duration": False,
            "language": False,
            "actions": True,
        }
        self._editor_compact_mode: bool | None = None
        self._editor_compact_visibility: tuple[bool, ...] | None = None
        self._studio_shortcuts: list[QShortcut] = []
        self._performance_dialog = None
        # Re-keyed from the shortcut registry in _install_shortcuts.
        self._performance_shortcut = QShortcut(QKeySequence("Ctrl+Shift+P"), self)
        self._performance_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._performance_shortcut.activated.connect(self._show_performance_panel)
        self._command_callbacks: dict[str, object] = {}
        self._shortcut_lookup: dict[str, str] = {}
        self._review_space_pending = False
        self._review_space_generation = 0
        self._review_space_playing = False
        # Active or just-finished review replay (studio_review.ReviewPlayback).
        self._review_playback = None
        self._review_seeking = False
        self._review_edit_lock: dict[str, str] | None = None
        self._event_filter_installed = False
        self._focus_signal_connected = False
        self._native_key_filter = None
        self._studio_session_id = uuid.uuid4().hex
        self._studio_startup_started_perf = 0.0
        self._studio_startup_project_id = ""
        self._studio_startup_media_path = ""
        self._studio_startup_milestones: dict[str, float] = {}
        self.last_open_profile: dict[str, float] = {}
        self.last_close_profile: dict[str, float] = {}
        self._close_requested = False
        self._close_complete = False
        self._close_thread: threading.Thread | None = None
        self._shortcut_values = self._load_shortcut_values()
        from .interaction_runtime import InteractionRuntimeAudit
        self._interaction_runtime_audit = InteractionRuntimeAudit(self)
        self.runtime_settings = getattr(getattr(parent, "legacy", None), "RUNTIME_SETTINGS", {})
        self.setAcceptDrops(True)
        from .studio_workspace import StudioWorkspaceBuilder
        builder = StudioWorkspaceBuilder(
            self,
            advanced_live_canvas_type=AdvancedLiveCanvas,
            cue_badge_delegate_type=CueBadgeDelegate,
            cue_index_delegate_type=CueIndexDelegate,
            cue_table_model_type=CueTableModel,
            mpv_canvas_type=MpvCanvas,
            position_overlay_type=SubtitlePositionOverlay,
            waveform_timeline_type=WaveformTimeline,
            subtitle_editor_type=_SubtitleEditCardEditor,
            icon=_icon,
            icon_label=_icon_label,
            time_spinbox=_time_spinbox,
        )
        self._workspace_ready = False
        self._workspace_build_profile = []
        self._workspace_steps = builder.build_steps()
        self._workspace_build_timer = QTimer(self)
        self._workspace_build_timer.setSingleShot(True)
        self._workspace_build_timer.timeout.connect(self._advance_workspace_build)
        if deferred_build:
            return
        for _stage in self._workspace_steps:
            pass
        self._finish_workspace_initialization()

    # The generated-layer tools attach live canvas editors and hundreds of
    # controls. Ordinary subtitle projects need neither until a layer is used.
    @cached_property
    def shape_card(self):
        from .studio_workspace import artwork_card
        return artwork_card(self, 'shape')

    @cached_property
    def text_card(self):
        from .studio_workspace import artwork_card
        return artwork_card(self, 'text')

    def resume_workspace_construction(self):
        if not self._workspace_ready and self._workspace_steps is not None and not self._close_requested:
            self._workspace_build_timer.start(0)

    def pause_workspace_construction(self):
        self._workspace_build_timer.stop()

    def finish_workspace_construction(self):
        """Compatibility for synchronous callers of MainWindow.studio_page."""
        self._workspace_build_timer.stop()
        if self._workspace_ready:
            return
        for _stage in self._workspace_steps:
            pass
        self._finish_workspace_initialization()

    def discard_workspace_construction(self, callback):
        self._workspace_build_timer.stop()
        if self._workspace_steps is not None:
            self._workspace_steps.close()
            self._workspace_steps = None
        self._close_requested = True
        self._decoder_cut_stop = None
        self._next_decoder_cut_stop = None
        from .project_loudness_panel import retire_gain_controls
        retire_gain_controls(self)
        self._retire_library_work()
        app = QApplication.instance()
        if app is not None and self._event_filter_installed:
            unlisten_app_events(self)
            self._event_filter_installed = False
        if app is not None and self._focus_signal_connected:
            app.focusChanged.disconnect(self._restore_edit_card_focus)
            self._focus_signal_connected = False
        if app is not None and self._native_key_filter is not None:
            app.removeNativeEventFilter(self._native_key_filter)
            self._native_key_filter = None
        self._qc_scan_token = getattr(self, '_qc_scan_token', 0) + 1
        qc_worker = getattr(self, '_qc_worker', None)
        if qc_worker is not None:
            qc_worker.close()
        if getattr(self, '_caption_draft', None) is not None:
            self._cancel_canvas_inline_edit()
        self._construction_close_callback = callback
        audio = getattr(self, 'audio_engine', None)
        if audio is not None and audio._thread.isRunning():
            audio._thread.finished.connect(self._construction_stopped, Qt.ConnectionType.QueuedConnection)
            audio.request_shutdown()
        else:
            QTimer.singleShot(0, self, self._construction_stopped)

    def _construction_stopped(self):
        self._project_heap.close()
        self._playback_gc_budget.close()
        self._gui_thread_handoff.release()
        callback, self._construction_close_callback = self._construction_close_callback, None
        self.deleteLater()
        if callback is not None:
            callback()

    def _advance_workspace_build(self):
        from ..diagnostics.navigation_timing import phase
        if self._workspace_ready or self._workspace_steps is None:
            return
        idle_allowed = getattr(self, '_idle_build_allowed', None)
        if idle_allowed is not None and not idle_allowed():
            self._workspace_build_timer.start(180)
            return
        from ..design.gui_slices import GUI_YIELD
        turn = perf_counter()
        try:
            while True:
                started = perf_counter()
                with phase('studio.construct.section'):
                    stage = next(self._workspace_steps)
                self._workspace_build_profile.append(dict(completed=stage if stage is not GUI_YIELD else 'GUI slice', ms=round((perf_counter()-started)*1000, 3)))
                if stage is not GUI_YIELD:
                    self.workspace_build_progress.emit(stage)
                if perf_counter() - turn >= 0.004 or self._workspace_steps is None or self._close_requested:
                    break
            # A 1 ms Windows timer can cost a whole scheduler tick per slice.
            # A single-shot zero timer still yields to queued input and paints.
            self._workspace_build_timer.start(12 if idle_allowed is not None else 0)
        except StopIteration:
            try:
                self._finish_workspace_initialization()
                self.workspace_built.emit()
            except Exception as exc:
                self._workspace_initialization_failed(exc)
        except Exception as exc:
            self._workspace_build_timer.stop()
            self._workspace_initialization_failed(exc)

    def _workspace_initialization_failed(self, exc):
        import traceback
        self._workspace_ready = False
        self._workspace_build_timer.stop()
        self._workspace_failure = traceback.format_exc()
        self._studio_trace('WORKSPACE_BUILD_FAILED', error=str(exc), traceback=self._workspace_failure)
        self.workspace_build_failed.emit(self._workspace_failure)

    @navigation_timed('studio.construct.finish')
    def _finish_workspace_initialization(self):
        # One explicit native group preserves clipping/stacking for the video
        # and its editor without promoting the surrounding workspace panels.
        from ..design.native_surfaces import cover_native_video
        cover_native_video(self.video_overlay_host)
        # The editor paints in its own sibling layout row, below video.
        import weakref
        from . import shortcut_registry
        page_ref = weakref.ref(self)

        def _registry_changed(values, page_ref=page_ref):
            page = page_ref()
            if page is None:
                raise RuntimeError("Studio page gone")  # the registry drops this listener
            page._shortcut_registry_changed(values)

        shortcut_registry.subscribe(_registry_changed)
        self.destroyed.connect(lambda *_args, callback=_registry_changed: shortcut_registry.unsubscribe(callback))
        self._install_shortcuts()
        # 2026-11-16 (user): 「问问兔白」 on the subtitle list row, left of 「AI 工具」.
        from .studio_bunny_entry import install as _install_bunny_entry
        _install_bunny_entry(self)
        app = QApplication.instance()
        if app is not None:
            listen_app_events(self, self._APP_EVENT_TYPES)
            self._event_filter_installed = True
            app.focusChanged.connect(self._restore_edit_card_focus)
            self._focus_signal_connected = True
            if os.name == "nt":
                self._native_key_filter = _StudioNativeKeyFilter(self)
                app.installNativeEventFilter(self._native_key_filter)
        self.waveform_ready_signal.connect(self._waveform_ready)
        self.waveform_failed_signal.connect(self._waveform_failed)
        self.waveform_progress_signal.connect(self._waveform_progress)
        self.startup_milestone_signal.connect(
            self._apply_startup_milestone_signal, Qt.ConnectionType.QueuedConnection
        )
        self.media_ingest_ready_signal.connect(self._media_ingest_ready)
        self.danmaku_discovery_signal.connect(self._danmaku_discovery_ready)
        self.project_media_probe_ready_signal.connect(self._project_media_probe_ready)
        self.ai_ready_signal.connect(self._ai_ready)
        self.ai_failed_signal.connect(self._ai_failed)
        self.reasr_ready_signal.connect(self._reasr_ready)
        self.reasr_failed_signal.connect(self._reasr_failed)
        self.subtitle_task_signal.connect(self._subtitle_task_event)
        self.ass_ready_signal.connect(self._ass_ready)
        self.ass_failed_signal.connect(self._ass_failed)
        self.autosave_ready_signal.connect(self._autosave_ready)
        self.autosave_failed_signal.connect(self._autosave_failed)
        # These signals are emitted by Python worker threads.  Make the GUI
        # handoff explicit: an AutoConnection can otherwise execute the slot
        # against the sender QObject's main-thread affinity while the actual
        # emit originates in a native Python thread.  That leaves a completed
        # renderer file on disk but never publishes its pixels to the child
        # canvas in some headed Windows sessions.
        queued = Qt.ConnectionType.QueuedConnection
        self.ai_stage_signal.connect(self._ai_stage_changed, queued)
        self.ai_web_theme_signal.connect(self._ai_web_theme_ready, queued)
        self.ai_refine_signal.connect(self._ai_refine_ready, queued)
        self.ai_web_adjust_signal.connect(self._web_adjust_ready, queued)
        self.ai_stream_line_signal.connect(self._ai_stream_line, queued)
        self.ai_provider_probe_signal.connect(self._ai_provider_probe_finished, queued)
        self.ai_provider_progress_signal.connect(self._ai_provider_progress, queued)
        self.ai_revision_signal.connect(self._ai_revision_ready, queued)
        self.ai_revision_failed_signal.connect(self._ai_revision_failed, queued)
        self.advanced_preview_ready_signal.connect(self._advanced_preview_ready, queued)
        self.advanced_preview_failed_signal.connect(self._advanced_preview_failed, queued)
        self.ai_variant_preview_ready_signal.connect(self._ai_variant_preview_ready, queued)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(80)
        self._preview_timer.timeout.connect(self._refresh_ass_preview)
        self._edit_preview_timer = QTimer(self)
        self._edit_preview_timer.setSingleShot(True)
        self._edit_preview_timer.setInterval(80)
        self._edit_preview_timer.timeout.connect(self._flush_edit_preview)
        from ..diagnostics.editor_diagnostics import register_page
        register_page(self)
        self._transform_preview_timer = QTimer(self)
        self._transform_preview_timer.setSingleShot(True)
        self._transform_preview_timer.setInterval(24)
        self._transform_preview_timer.timeout.connect(self._flush_transform_preview)
        self._advanced_preview_timer = QTimer(self)
        self._advanced_preview_timer.setSingleShot(True)
        self._advanced_preview_timer.setInterval(220)
        self._advanced_preview_timer.timeout.connect(self._flush_advanced_preview_request)
        # A native Python rendering thread cannot rely on PySide's PyObject
        # signal marshalling to wake the GUI loop on every Windows session.
        # Keep the public signals for compatibility, but publish internal
        # renderer results through a lock-safe queue drained on the GUI thread.
        self._advanced_preview_publish_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._advanced_preview_publish_timer = QTimer(self)
        self._advanced_preview_publish_timer.setInterval(16)
        self._advanced_preview_publish_timer.timeout.connect(
            self._drain_advanced_preview_results
        )
        self._advanced_preview_publish_timer.start()
        self._advanced_seek_timer = QTimer(self)
        self._advanced_seek_timer.setSingleShot(True)
        self._advanced_seek_timer.setInterval(250)
        self._advanced_seek_timer.timeout.connect(self._queue_selected_advanced_preview)
        self._initial_preview_timer = QTimer(self)
        self._initial_preview_timer.setSingleShot(True)
        self._initial_preview_timer.setInterval(1_000)
        self._initial_preview_timer.timeout.connect(self._refresh_ass_preview)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(1_000)
        self._autosave_timer.timeout.connect(self._autosave)
        self.cover_ready_signal.connect(self._cover_backfill_ready)
        self._visual_update_timer = QTimer(self)
        self._visual_update_timer.setSingleShot(True)
        # Cue counters and QC scan the full project. They are analysis, not
        # frame-critical feedback, so keep them out of the typing/selection path.
        self._visual_update_timer.setInterval(350)
        self._visual_update_timer.timeout.connect(self._flush_deferred_updates)
        self._manual_learning_timer = QTimer(self)
        self._manual_learning_timer.setSingleShot(True)
        self._manual_learning_timer.setInterval(1_500)
        self._manual_learning_timer.timeout.connect(self._commit_manual_term_learning)
        QTimer.singleShot(0, lambda: self._show_teach_hint("studio"))
        # 2026-09-19 进工程提速：把打开路径上的重 import 从 begin() 挪到页面
        # 空闲预热（首次打开曾为 studio_mpv/studio_project 的 import 链付出
        # 数百毫秒主线程成本）。绝不能与媒体挂载抢跑——singleShot(0) 只是
        # 让 import 在首帧绘制后的事件循环空档执行。
        def _preimport_open_path_modules():
            if getattr(self, "_close_requested", False):
                return
            try:
                from ..timeline import razor_splice, studio_clip_edit  # noqa: F401
                if os.getenv("TWOBYTE_UNIFIED_STUDIO") == "1":
                    # These imports otherwise block dispatch of the first cut.
                    from ..timeline import native_projection, cut_clock, studio_ripple_target  # noqa: F401
                    from . import native_intent, field_projection  # noqa: F401
                    from ..playback import native_playback  # noqa: F401
                    from ..app import newbie_tasks, onboarding  # noqa: F401
                from ..playback import studio_mpv  # noqa: F401
                from ..media import media_availability  # noqa: F401
                from ..projects.studio_project import load_project  # noqa: F401
            except Exception:
                pass
        QTimer.singleShot(0, _preimport_open_path_modules)
        # 二十六轮：渲染服务预热必须避开启动窗口——启动 2.5s 就 warm 时，
        # 冷 webpack 缓存的全量打包（重 CPU/IO）正好砸在媒体挂载上，用户实测
        # "整个视频层黑屏、约两分钟才开始播放"。改为工程打开确认含特效字幕
        # 且媒体 READY 后再延迟 15s 预热；无特效字幕的工程永不预热。
        QTimer.singleShot(8000, self._maybe_schedule_web_renderer_warm)

        # Row notifications publish the visible order before deferred QC.
        model = self.cue_model
        for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset, model.layoutChanged):
            signal.connect(self._sync_list_extent)
        self.jump_spin.lineEdit().textEdited.connect(lambda _: setattr(self, "_jump_pending", True))
        self._workspace_ready = True
        self._workspace_steps = None
        QTimer.singleShot(0, self, self._prewarm_find_dialog)
        QTimer.singleShot(0, self, self.cover_controller.prewarm_editor)

    def _maybe_schedule_web_renderer_warm(self, attempts: int = 6) -> None:
        if getattr(self, "_close_requested", False):
            return
        if self.project is None or getattr(self.video, "_startup_state", "") != "READY":
            # 工程还没打开/媒体未就绪——10s 后再看，最多 6 次（约 1 分钟）。
            if attempts > 1:
                QTimer.singleShot(10_000, self, lambda: self._maybe_schedule_web_renderer_warm(attempts - 1))
            return
        try:
            has_web_cue = any(
                isinstance((payload or {}).get("webTheme"), dict) and payload["webTheme"]
                for payload in (self.project.style_recipes or {}).values()
            )
        except Exception:
            has_web_cue = False
        if not has_web_cue:
            return
        QTimer.singleShot(15_000, self._warm_web_renderer_service)

    def _warm_web_renderer_service(self) -> None:
        if getattr(self, "_close_requested", False):
            return
        try:
            from ..rendering.live_web_preview import live_preview_enabled

            if not live_preview_enabled():
                return
        except Exception:
            return

        def warm_work() -> None:
            try:
                from ..rendering.renderer_service import GLOBAL_RENDERER_SERVICE

                GLOBAL_RENDERER_SERVICE.warm_live()
            except Exception:
                pass

        threading.Thread(
            target=warm_work, daemon=True, name="web-renderer-warm",
        ).start()

    def _load_shortcut_values(self) -> dict[str, str]:
        """Studio bindings from the shared registry (2026-10-13).

        The registry keeps the historic migrations (merge tool M→B, review
        R/Shift+R) and never lets a new default steal a key the user chose:
        such a command stays unbound and is reported in the shortcut settings.
        """
        from . import shortcut_registry
        values, unbound = shortcut_registry.load_values(shortcut_registry.read_stored())
        self._new_shortcut_conflicts = [key for key in unbound if key in STUDIO_COMMANDS]
        return {key: values[key] for key in STUDIO_COMMANDS}

    def _studio_trace(self, event: str, **fields: object) -> None:
        """Queue Studio diagnostics without filesystem work on the GUI thread."""
        readiness = self.__dict__.get('_readiness')
        loading = getattr(readiness, 'loading', None)
        # This logger is also called by data workers: never query QWidget or
        # a native handle here, and never label an explicitly stale callback
        # as belonging to the new open request.
        current_generation = fields.get('generation', getattr(readiness, 'generation', None))
        if (loading is not None and current_generation == getattr(readiness, 'generation', None)
                and (loading.active or event.startswith(('STUDIO_OPEN','STUDIO_READY')))):
            fields.setdefault('operation_id', f'load-{id(loading):x}-{loading.generation}')
            fields.setdefault('loading_generation', loading.generation)
        fields.setdefault("project_id", getattr(self.project, "project_id", None))
        fields.setdefault("revision", getattr(getattr(self.project, "_studio_state_runtime", None), "revision", None))
        GLOBAL_STUDIO_TRACE.emit(event, fields)
        # The support bundle needs operation boundaries, not per-frame player
        # chatter. The existing detailed runtime trace remains independent.
        if not (event.startswith(('INLINE_', 'EDIT_PREVIEW_', 'CLOSE_CLEANUP_')) or event in
                {'E_EDIT', 'EDITOR_CREATED', 'ASS_PREPARED', 'PLAYER_SUBTITLE_SUBMITTED', 'STUDIO_READY_GATE'}):
            return
        from ..diagnostics.editor_diagnostics import record
        editor = getattr(self, '_canvas_editor', None)
        record(event, **dict(fields, project_id=str(getattr(getattr(self, 'project', None), 'project_id', '')),
                            ass_generation=getattr(self, '_ass_generation', 0),
                            input_id=getattr(editor, 'input_sequence', None)))

    def _studio_startup_begin(self, *, project_id: str, media_path: str = "") -> None:
        self._studio_startup_started_perf = perf_counter()
        self._studio_startup_project_id = str(project_id or "")
        self._studio_startup_media_path = str(media_path or "")
        self._studio_startup_milestones = {}
        self._studio_trace(
            "STUDIO_STARTUP_BEGIN",
            project_id=self._studio_startup_project_id,
            media_path=self._studio_startup_media_path,
            studio_session_id=self._studio_session_id,
        )

    def _studio_mark_startup_milestone(self, name: str, **fields: object) -> bool:
        milestone = str(name or "").strip().upper()
        if not milestone or milestone in self._studio_startup_milestones:
            return False
        started = float(self._studio_startup_started_perf or 0.0)
        elapsed_ms = round((perf_counter() - started) * 1000.0, 3) if started else 0.0
        self._studio_startup_milestones[milestone] = elapsed_ms
        supplied_media_path = fields.pop("media_path", "")
        # The milestone owns elapsed_ms; drop any caller-supplied copy so the
        # **fields splat cannot collide with the explicit kwarg below.
        fields.pop("elapsed_ms", None)
        media_path = str(supplied_media_path or self._studio_startup_media_path)
        if not media_path and self.project is not None:
            media_path = str(self.project.media.path or "")
        self._studio_trace(
            milestone,
            milestone=milestone,
            elapsed_ms=elapsed_ms,
            project_id=self._studio_startup_project_id,
            media_path=media_path,
            studio_session_id=self._studio_session_id,
            **fields,
        )
        aliases = {
            "FIRST_FRAME_READY": "MPV_FIRST_FRAME",
            "FIRST_AUDIO_READY": "MPV_FIRST_AUDIO",
        }
        alias = aliases.get(milestone)
        if alias and alias not in self._studio_startup_milestones:
            self._studio_startup_milestones[alias] = elapsed_ms
            self._studio_trace(
                alias,
                milestone=alias,
                elapsed_ms=elapsed_ms,
                project_id=self._studio_startup_project_id,
                media_path=media_path,
                studio_session_id=self._studio_session_id,
                **fields,
            )
        return True

    def _apply_startup_milestone_signal(self, name: str, fields: object) -> None:
        """Apply worker-originated startup telemetry on the Qt GUI thread."""
        payload = dict(fields) if isinstance(fields, Mapping) else {}
        self._studio_mark_startup_milestone(str(name), **payload)

    def _queue_startup_milestone(self, name: str, **fields: object) -> None:
        self.startup_milestone_signal.emit(str(name), dict(fields))

    def _save_shortcut_values(self) -> None:
        # One store for every page; other Studio settings keys are kept.
        from . import shortcut_registry
        shortcut_registry.save_values(dict(self._shortcut_values))

    def _shortcut_registry_changed(self, values: dict) -> None:
        """Bindings saved elsewhere (application settings) apply at once."""
        studio = {key: values.get(key, "") for key in STUDIO_COMMANDS}
        if studio != getattr(self, "_shortcut_values", None):
            self._shortcut_values = studio
            self._install_shortcuts()

    def _native_keys_blocked(self) -> bool:
        """A modal card over the main window owns the keyboard."""
        cover = getattr(self, 'cover_controller', None)
        if cover is not None and cover.blocks_workspace_input():
            return True
        owner=self.window()
        loading=getattr(owner, '_studio_loading_session', None)
        if loading is not None and getattr(getattr(loading, '_input_lease', None), 'held', False):
            return True
        host = getattr(owner, "_modal_host", None)
        return bool(host is not None and host.isVisible())

    def _studio_preferences(self) -> dict[str, object]:
        # Read again only when the file changed (2026-11-19: the library and
        # autosave re-read it on the GUI thread, 0.1-0.25 s on a busy disk).
        path = studio_settings_path()
        try:
            stat = path.stat()
            key = (str(path), stat.st_mtime_ns, stat.st_size)
        except OSError:
            return {}
        cached = _STUDIO_PREFERENCES_CACHE.get('value')
        if cached is not None and cached[0] == key:
            return dict(cached[1])
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            value = payload.get("studio_preferences", {}) if isinstance(payload, dict) else {}
            value = dict(value) if isinstance(value, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}
        _STUDIO_PREFERENCES_CACHE['value'] = (key, value)
        return dict(value)

    def _changed_outside_undo(self) -> None:
        """The film was changed by something that is no undo step. Closing asked nothing and no recovery point was
        written for these; the next opening had the old value back."""
        if self.project is not None:
            self._recovered_autosave_pending = True
            self._schedule_autosave()

    def _schedule_autosave(self) -> None:
        self._autosave_generation += 1
        preferences = self._studio_preferences()
        if preferences.get("autosave_enabled", True) is False:
            self._autosave_timer.stop()
            return
        try:
            seconds = max(5, int(preferences.get("autosave_interval_seconds", 30)))
        except (TypeError, ValueError):
            seconds = 30
        try:
            idle_seconds = max(0.25, float(preferences.get("autosave_idle_seconds", 3)))
        except (TypeError, ValueError):
            idle_seconds = 3.0
        self._autosave_deadline.configure(seconds, idle_seconds)
        delay = self._autosave_deadline.mark_dirty(time.monotonic())
        self._autosave_timer.start(max(1, round(delay * 1000)))

    def _install_shortcuts(self) -> None:
        for shortcut in self._studio_shortcuts:
            shortcut.deleteLater()
        self._studio_shortcuts.clear()
        self._command_callbacks = {
            "play_pause": self._toggle_playback,
            "selection_tool": lambda: self._set_timeline_tool("selection"),
            "track_forward_tool": lambda: self._set_timeline_tool("track_forward"),
            "match_frame": self._match_frame,
            "audio_transition_quick": lambda: self._apply_default_transition("audio"),
            "video_transition": lambda: self._apply_default_transition("video"),
            "audio_transition": lambda: self._apply_default_transition("audio"),
            "razor_tool": lambda: self._set_timeline_tool("razor"),
            "split_at_playhead": self._split_video_at_playhead,
            "freeze_frame": self._freeze_frame_at_playhead,
            "frame_hold": lambda: self._frame_hold('hold'),
            "insert_frame_hold": lambda: self._frame_hold('insert'),
            "paste_attributes": self._paste_attributes,
            "merge_tool": lambda: self._set_timeline_tool("merge"),
            "object_mask_tool": lambda: self._set_timeline_tool("object_mask"),
            "trim_start": lambda: self._trim_to_playhead("start"),
            "trim_end": lambda: self._trim_to_playhead("end"),
            "mark_in": self._mark_in,
            "mark_out": self._mark_out,
            "save_current_frame": self._save_current_frame,
            "add_marker": self._add_timeline_marker,
            "add_io_candidate": self._add_io_candidate,
            "delete": self._delete_current,
            "ripple_delete": self._ripple_delete,
            "undo": self._undo_interactive,
            "redo": self._redo_interactive,
            "redo_alt": self._redo_interactive,
            "save": self.save,
            "frame_left": lambda: self._frame_step(True),
            "frame_right": lambda: self._frame_step(False),
            "previous_cue": lambda: self._step_cue(-1),
            "next_cue": lambda: self._step_cue(1),
            "reverse": lambda: self._shuttle(-1),
            "pause": lambda: self._shuttle(0),
            "forward": lambda: self._shuttle(1),
            "toggle_snap": lambda: self.snap_toggle.setChecked(not self.snap_toggle.isChecked()),
            "split": self._split_current,
            "merge": self._merge_next,
            "translate_selected": self._translate_selected,
            "merge_translate": lambda: self._translate_selected(merge=True),
            "merge_previous": lambda: self.cue_controller.merge_with_neighbor(-1),
            "merge_next": lambda: self.cue_controller.merge_with_neighbor(1),
            "confirm_review": self._confirm_current_review,
            "confirm_next_review": lambda: self._confirm_current_review(play_next=True),
            "reasr_review": self._reasr_current,
            "toggle_review": lambda: self._set_review_mode(not self._review_mode),
            "skip_review": self._skip_current_review,
            "exit_review": self._exit_review,
            "add_subtitle": self._add_subtitle_at_playhead,
            "track_gain": self._show_gain,
            "track_mixer": self._show_track_gain,
            # 2026-10-13: formerly hard-wired in the dispatcher, now rebindable.
            "edit_at_playhead": self._shortcut_edit_at_playhead,
            "select_all": self._shortcut_select_all,
            "copy_style": self._shortcut_copy_style,
            "paste_style": self._shortcut_paste_style,
            "performance_panel": self._show_performance_panel,
            "find": self._open_find_replace,
            "find_replace": self._open_find_replace,
            "review_play_context": self._shortcut_review_play,
            "review_previous": lambda: self._step_priority(-1),
            "review_next": lambda: self._step_priority(1),
            "review_next_w": lambda: self._step_priority(1),
            "review_next_a": lambda: self._step_priority(1),
            "review_previous_s": lambda: self._step_priority(-1),
            "review_previous_d": lambda: self._step_priority(-1),
            "review_adopt_1": lambda: self._adopt_review_candidate(0),
            "review_adopt_2": lambda: self._adopt_review_candidate(1),
            "review_adopt_3": lambda: self._adopt_review_candidate(2),
            "review_adopt_4": lambda: self._adopt_review_candidate(3),
            "review_cycle_pronoun": self._flip_review_pronouns,
            "adopt_suggestion": self._adopt_highlighted_suggestion,
        }
        # 2026-10-17: jump, zoom, nudge, export, panels... (one module, same registry).
        from .studio_shortcut_actions import extra_command_callbacks
        self._command_callbacks.update(extra_command_callbacks(self))
        from .listen_check_ui import listen_callbacks
        self._command_callbacks.update(listen_callbacks(self))
        card = getattr(self, 'subtitle_edit_card', None)
        if card is not None:
            card.setProperty('navigationKey', self._shortcut_key_text('jump_cue_boundary'))
            card.update_hint()
        if getattr(self,'_new_shortcut_conflicts',None):
            bind_text(self.save_state,'新增快捷键与已有自定义绑定冲突，已保留原绑定；请在快捷键设置中改绑')
        from . import shortcut_registry
        self._shortcut_lookup.clear()
        self._review_shortcut_lookup = {}
        for command_id in self._command_callbacks:
            sequence = shortcut_registry.normalize(self._shortcut_values.get(command_id, ""))
            if not sequence:
                continue
            action = shortcut_registry.BY_ID.get(command_id)
            if action is not None and action.scope == "studio.listen":
                continue  # the listen-check list takes its own keys, and only while it has the focus
            target = (self._review_shortcut_lookup if action is not None and action.scope == "studio.review"
                      else self._shortcut_lookup)
            target.setdefault(sequence, command_id)
        # Window-level shortcuts that must also work while a text box has focus
        # (find/replace, performance panel) follow the same bindings.
        for attribute, command_id in (("_find_replace_shortcut", "find_replace"), ("_find_shortcut", "find"),
                                      ("_performance_shortcut", "performance_panel")):
            shortcut = getattr(self, attribute, None)
            if shortcut is not None:
                shortcut.setKey(QKeySequence(self._shortcut_values.get(command_id, "")))
        # The timeline's own select-all key (a standalone timeline keeps Ctrl+A)
        # and the key its selected-gap hint names.
        self.timeline.select_all_key = self._shortcut_values.get("select_all", "")
        self.timeline.delete_key = self._shortcut_values.get("delete", "")
        self.timeline.update()
        self._refresh_shortcut_tooltips()
        if getattr(self, 'panel_layout', None) is not None:
            self.panel_layout.changed.emit()
        if getattr(self, "project", None) is not None and getattr(self, "video_empty_note", None) is not None:
            self._sync_video_empty_state()  # the empty-timeline note names the undo key
        # 2026-09-19：焦点看门狗——mpv/预览子窗口的异步操作可能在编辑自愈
        # 之后再次把 Win32 焦点打到 NULL。仅在本应用处于前台时低频收回，
        # 绝不打扰用户正在使用的其他应用。
        focus_watchdog = getattr(self, "_focus_watchdog", None)
        if focus_watchdog is None:
            focus_watchdog = self._focus_watchdog = QTimer(self)
            focus_watchdog.setInterval(2000)
            focus_watchdog.timeout.connect(self._focus_watchdog_tick)
        if not focus_watchdog.isActive():
            focus_watchdog.start()

    def _focus_watchdog_tick(self) -> None:
        try:
            app = QApplication.instance()
            if (
                app is None
                or app.applicationState() != Qt.ApplicationState.ApplicationActive
                or not self.isVisible()
            ):
                return
            # 模态/弹出对话框（颜色选择器等）打开期间绝不抢焦点：抢走焦点
            # 会让对话框内的 QLineEdit 触发 editingFinished（失焦即提交），
            # 把用户正在输入的 HEX 中间态吞掉并回写上一合法值（2026-09-20
            # 「HEX 输入被纠正成黑色」根因）。
            if QApplication.activeModalWindow() is not None:
                return
            active = QApplication.activeWindow()
            if self.panel_layout.view.owns_window(active):
                return
            focus_missing = active is None
            if os.name == "nt" and not focus_missing:
                import ctypes

                focus_missing = not ctypes.windll.user32.GetFocus()
            if focus_missing or QApplication.activeWindow() is not self.window():
                if not self._editing_has_focus():
                    self._reclaim_window_focus()
        except Exception:
            pass

    _FILTERED_EVENT_TYPES = frozenset({
        QEvent.Type.MouseButtonDblClick,
        QEvent.Type.MouseButtonPress,
        QEvent.Type.InputMethodQuery,
        QEvent.Type.InputMethod,
        QEvent.Type.ShortcutOverride,
        QEvent.Type.KeyPress,
        QEvent.Type.Wheel,
        QEvent.Type.Move,
        QEvent.Type.Resize,
        QEvent.Type.Show,
        QEvent.Type.DevicePixelRatioChange,
        QEvent.Type.ApplicationDeactivate,
        QEvent.Type.ApplicationActivate,
        QEvent.Type.WindowDeactivate,
        QEvent.Type.WindowActivate,
    })
    # Every type eventFilter reads as the application-wide listener
    # (design/app_events.py); all other events never reach Python for it.
    _APP_EVENT_TYPES = _FILTERED_EVENT_TYPES | frozenset({
        QEvent.Type.FocusIn, QEvent.Type.FocusOut, QEvent.Type.KeyRelease, QEvent.Type.MouseMove,
    })
    _FIND_INPUT_EVENTS = frozenset({
        QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.ShortcutOverride,
        QEvent.Type.InputMethod, QEvent.Type.InputMethodQuery, QEvent.Type.FocusIn, QEvent.Type.FocusOut,
    })

    def eventFilter(self, watched, event) -> bool:
        state = vars(self)
        event_type = event.type()
        if event_type in _MOVE_OR_RESIZE and watched is not self and watched is not state.get('video'):
            # 2026-12-08: a divider step moves and resizes ~100 widgets and each event came
            # through every check below before the geometry exit further down.
            scroll = state.get('project_library_scroll')
            if (watched is not state.get('context_drawer') and watched is not state.get('video_overlay_host')
                    and watched is not self.window() and (scroll is None or watched is not scroll.viewport())):
                return False
        if (event_type in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride)
                and isinstance(event, QKeyEvent) and event.key() in
                (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta)):
            return False  # No command is bound to a bare modifier. Let Qt propagate it.
        if (event_type == QEvent.Type.KeyPress and isinstance(event, QKeyEvent)
                and event.key() == Qt.Key_K and event.modifiers() == Qt.ControlModifier
                and watched is self.__dict__.get('timeline') and watched.hasFocus()
                and self.isActiveWindow() and not QApplication.activeModalWidget()
                and not self._review_mode and not self.__dict__.get('_caption_following')
                and self._shortcut_lookup.get('Ctrl+K') == 'split_at_playhead'):
            if (not self._native_keys_blocked() and not self._editing_has_focus()
                    and not state.get('_studio_ime_composing')):
                duplicate = event.timestamp() and state.get('_native_shortcut_claim') == ('Ctrl+K', event.timestamp())
                if not duplicate and not event.isAutoRepeat():
                    self._deferred_frame_step = self._frame_step_boundary_target = None
                    self._run_shortcut_callback('split_at_playhead', 'Ctrl+K', self._command_callbacks['split_at_playhead'])
                event.accept()
                return True
        if event_type in self._FIND_INPUT_EVENTS and isinstance(watched, QWidget):
            find = state.get('_find_dialog', None)
            if find is not None and find.isVisible() and (watched is find or find.isAncestorOf(watched)):
                if event_type in (QEvent.Type.KeyPress, QEvent.Type.InputMethod):
                    from ..playback.playback_gc_budget import note_gui_interaction
                    note_gui_interaction()
                return False
        # QWidget broadcasts activation to the whole child tree. Transport
        # and frame stepping belong to the workbench window, once per change.
        if event_type in (QEvent.Type.WindowActivate, QEvent.Type.WindowDeactivate):
            if watched is not self and watched is not self.window():
                return False
        if event_type in (QEvent.Type.ApplicationActivate, QEvent.Type.WindowActivate,
                          QEvent.Type.DevicePixelRatioChange) and watched in (self, self.window(), QApplication.instance()):
            self._queue_foreground_transport_restore()
        if event_type in (QEvent.Type.MouseButtonPress, QEvent.Type.Wheel):
            self._deferred_frame_step = None
            self._frame_step_boundary_target = None
        if event_type in (QEvent.Type.ApplicationDeactivate, QEvent.Type.WindowDeactivate):
            self._cancel_frame_step(all_pending=True)
        if event_type == QEvent.Type.KeyRelease and isinstance(event, QKeyEvent) and not event.isAutoRepeat():
            self._cancel_frame_step()
        if event_type == QEvent.Type.FocusIn and self._editing_has_focus():
            self._cancel_frame_step(all_pending=True)
        if event_type == QEvent.Type.MouseMove:
            if event.buttons():
                self._last_editor_input = perf_counter()
                from ..playback.playback_gc_budget import note_gui_interaction
                note_gui_interaction()
            return False
        # Application-wide filters also receive every Polish/Paint/style
        # event generated while hundreds of hidden controls settle. Reject
        # those before Python property and Qt viewport lookups; keep the
        # three early handlers that are not in the main dispatch set.
        if event_type not in self._FILTERED_EVENT_TYPES and event_type not in (
                QEvent.Type.FocusIn, QEvent.Type.FocusOut, QEvent.Type.InputMethod, QEvent.Type.KeyRelease):
            return False
        if event_type in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick,
                          QEvent.Type.KeyPress, QEvent.Type.Wheel, QEvent.Type.InputMethod):
            self._last_editor_input = perf_counter()
            from ..playback.playback_gc_budget import note_gui_interaction
            note_gui_interaction()
        if (event_type in (QEvent.Type.KeyPress,QEvent.Type.InputMethod,QEvent.Type.FocusIn)
                and getattr(self,'cue_controller',None) is not None):
            self.cue_controller.flush_table_activation()
        if event_type == QEvent.Type.Resize and self._hub_ui_ready and not self._close_requested:
            scroll = state.get('project_library_scroll')
            if scroll is not None and watched is scroll.viewport():
                # Not while a project is opening: the library is about to be
                # left, and rebuilding it there was 0.2 s of the page switch.
                loading = getattr(self.window(), '_studio_loading_session', None)
                opening = (getattr(state.get('_readiness'), 'active', False)
                           or getattr(loading, 'state', '') == 'preparing')
                if self.project is None and hasattr(self, '_hub_card_widgets') and not opening:
                    self._refresh_studio_empty_state(rescan=False)
        if (event_type in _GEOMETRY_EVENT_TYPES
                and watched not in (self, state.get('video'), state.get('context_drawer'), state.get('video_overlay_host'))
                and watched is not self.window()):
            return False
        consumed = state.get('_caption_consumed_commit_key', None)
        if (consumed is not None and isinstance(event,QKeyEvent) and event.key()==consumed
                and event_type in {QEvent.KeyPress,QEvent.KeyRelease,QEvent.ShortcutOverride}):
            if event_type == QEvent.KeyRelease and not event.isAutoRepeat():
                self._caption_consumed_commit_key = None
            event.accept()
            return True
        if (state.get('_caption_following', False)
                and event_type in {QEvent.Type.FocusIn, QEvent.Type.FocusOut, QEvent.Type.InputMethod}):
            if event_type != QEvent.Type.FocusOut or not self.panel_layout.view.changing:
                self._caption_float_event(watched, event)
        if event_type == QEvent.Type.FocusIn and watched is state.get('cue_text', None):
            self.timeline.set_subtitle_layer("original")
        if event_type == QEvent.Type.InputMethod:
            self._studio_ime_composing=bool(event.preeditString())
            return False
        if event_type not in self._FILTERED_EVENT_TYPES:
            return False
        if event_type in (QEvent.Type.MouseButtonDblClick, QEvent.Type.MouseButtonPress):
            if (isinstance(watched, QWidget) and (watched.property('workspaceControl')
                    or state.get('panel_layout') and self.panel_layout.view.changing)):
                # A layout action does not submit the caption float or the timeline editor.
                return False
            if (event_type == QEvent.Type.MouseButtonDblClick and watched is state.get('video_compositor')
                    and event.button() == Qt.MouseButton.LeftButton and watched.text_editor is None
                    and self.project is not None and not self._close_requested):
                # A title can be double-clicked through another layer *before*
                # it is selected. Leave hit testing and event ownership to the
                # normal canvas handler, with the editor present for this click.
                from .studio_workspace import prepare_title_hit_test
                prepare_title_hit_test(self, watched)
            if watched in {
                state.get('studio_toolbar', None),
                state.get('filename', None),
                state.get('save_state', None),
            }:
                if event_type == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                    self._toggle_window_maximized()
                    event.accept()
                    return True
                if event_type == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                    window = self.window()
                    global_pos = event.globalPosition().toPoint()
                    from ..app.window_constraints import begin_title_drag
                    begin_title_drag(window, global_pos,
                                     global_pos.y()-window.frameGeometry().top(), source=watched)
                    event.accept()
                    return True
        if state.get('_caption_following', False):
            self._caption_float_event(watched, event)
        float_window = state.get('subtitle_edit_dock', None)
        if (float_window is not None and float_window.isVisible()
                and event_type in {QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.DevicePixelRatioChange}
                and watched in {self, self.window(), getattr(self, 'video_overlay_host', None)}):
            float_window.schedule_fit()
        if self._subtitle_navigation_key_event(watched, event):
            return True
        canvas_editor = (
            state.get('_canvas_editor', None)
            if event_type in (QEvent.Type.InputMethodQuery, QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress)
            else None
        )
        follow_confirm = (state.get('_caption_following', False) and isinstance(event,QKeyEvent) and (
            event.key() in {Qt.Key_Return,Qt.Key_Enter,Qt.Key_Escape} and not event.modifiers() & Qt.ShiftModifier
            or event.key() in {Qt.Key_R,Qt.Key_W,Qt.Key_A,Qt.Key_D,Qt.Key_F,Qt.Key_E,Qt.Key_S}
                and event.modifiers()==Qt.ShiftModifier
            or event.key() == Qt.Key_C
                and event.modifiers() in {Qt.NoModifier, Qt.ShiftModifier}
            or state.get('_caption_split_session', None) is not None
                and event.key() in {Qt.Key_Z, Qt.Key_Y}
                and event.modifiers() in {Qt.ControlModifier, Qt.ControlModifier | Qt.ShiftModifier}))
        follow_context = (follow_confirm and isinstance(watched,QWidget) and (
            watched in {self,self.timeline,self.cue_table,self.cue_table.viewport()}
            or self.timeline.isAncestorOf(watched)))
        if (state.get('_caption_following', False) and isinstance(watched, QWidget)
                and (QApplication.activeModalWidget() is None
                     or self._caption_window_owns(QApplication.activeModalWidget()))
                and (self._caption_context_owns(watched) or follow_confirm and follow_context)
                and event_type in {QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride}
                and isinstance(event, QKeyEvent)):
            # E intentionally leaves playback input on the timeline. Its
            # confirmation keys still belong to this open editor session,
            # before review QShortcuts or a main-window default can run.
            if event_type == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            text_focus = watched is self.subtitle_edit_input or self.subtitle_edit_input.isAncestorOf(watched)
            if self._caption_editor_key(event, text_focus=text_focus):
                event.accept()
                return True
            return False
        if (self._review_mode and self.isVisible() and isinstance(watched, QWidget)
                and (watched is self or self.isAncestorOf(watched))
                and QApplication.activeModalWidget() is None
                and not state.get('_caption_following', False)
                and not self.panel_layout.view.only
                and event_type in {QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress}
                and isinstance(event, QKeyEvent)
                and event.key() == Qt.Key_Escape and event.modifiers() == Qt.NoModifier
                and not isinstance(watched, (QLineEdit, QPlainTextEdit, QAbstractSpinBox))):
            if event_type == QEvent.Type.KeyPress and not event.isAutoRepeat():
                self._exit_review()
            event.accept()
            return True
        if canvas_editor is not None and watched is canvas_editor:
            if (
                event.type() == QEvent.Type.InputMethodQuery
                and hasattr(canvas_editor, "diagnostic")
                and not getattr(canvas_editor, "_input_query_trace_pending", False)
            ):
                canvas_editor._input_query_trace_pending = True
                def trace_input_query(target=canvas_editor) -> None:
                    target._input_query_trace_pending = False
                    if target is state.get('_canvas_editor', None):
                        target.diagnostic.emit("INPUT_METHOD_QUERY", {"focus": target.hasFocus()})
                QTimer.singleShot(30, trace_input_query)
            if event.type() == QEvent.Type.ShortcutOverride and isinstance(event, QKeyEvent):
                if event.key() == Qt.Key.Key_E or bool(event.text()):
                    event.accept()
                    return True
            if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
                if (getattr(canvas_editor, "_preediting", False)
                        and event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape}):
                    # Let the editor/IME consume candidate confirmation first.
                    # This filter runs before the editor's keyPressEvent.
                    return False
                if event.key() == Qt.Key.Key_E:
                    self._studio_trace("KEY_E", editing=True, literal_input=True)
                if event.key() == Qt.Key.Key_Escape:
                    self._studio_trace("KEY_ESCAPE", editing=True)
                    self._cancel_canvas_inline_edit()
                    event.accept()
                    return True
                if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter}:
                    modifiers = event.modifiers()
                    if modifiers & Qt.KeyboardModifier.ShiftModifier and not modifiers & Qt.KeyboardModifier.ControlModifier:
                        self._studio_trace("KEY_SHIFT_ENTER", editing=True)
                        return super().eventFilter(watched, event)
                    self._studio_trace("KEY_ENTER", editing=True, control=bool(modifiers & Qt.KeyboardModifier.ControlModifier))
                    self._commit_canvas_inline_edit(
                        advance=bool(modifiers & Qt.KeyboardModifier.ControlModifier)
                    )
                    event.accept()
                    return True
            return super().eventFilter(watched, event)
        # 2026-10-22: a press reaches the top-level QWindow before the widget
        # under the pointer. isAncestorOf(QWindow) raised TypeError, and
        # PySide built that message by stat-ing every loaded module (about
        # 2 s per click in report-eb10). Decide on the widget's own press.
        pressed_widget = event_type == QEvent.Type.MouseButtonPress and isinstance(watched, QWidget)
        # The float already committed the external press above, without
        # swallowing it; the independent timeline inline editor keeps its route.
        editor = getattr(getattr(self, "timeline", None), "_inline_editor", None)
        if (
            editor is not None
            and pressed_widget
            and watched is not editor
            and not editor.isAncestorOf(watched)
        ):
            self.timeline._commit_inline_edit()
        wheel_owners = state.get('_wheel_scroll_owners', {})
        if event.type() == QEvent.Type.Wheel and watched in wheel_owners:
            popup_open = isinstance(watched, QComboBox) and watched.view().isVisible()
            if not popup_open:
                event.ignore()
                QApplication.sendEvent(wheel_owners[watched].viewport(), event)
                return True
        if watched is getattr(self, "video", None) and event.type() in {
            QEvent.Type.Move,
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.DevicePixelRatioChange,
        }:
            self.position_overlay.sync_to_video(self.video)
            self._sync_advanced_cue_overlay()
        if event_type == QEvent.Type.Resize and watched is getattr(self, "context_drawer", None):
            # Splitter drags resize the drawer without a page-level
            # resizeEvent; re-tier the tab labels from the drawer itself.
            self._update_context_tab_labels()
        if event.type() == QEvent.Type.ApplicationDeactivate:
            if hasattr(self, "advanced_cue_overlay"):
                self.ensure_active_subtitle_renderer(reason="application_deactivate")
        elif event.type() == QEvent.Type.ApplicationActivate or (
            watched is self.window()
            and event.type() in {
                QEvent.Type.WindowActivate,
                QEvent.Type.WindowDeactivate,
                QEvent.Type.Move,
            }
        ):
            if hasattr(self, "advanced_cue_overlay"):
                QTimer.singleShot(
                    0,
                    lambda: self._ensure_renderer_when_visible(
                        reason="window_activity",
                    ),
                )
        selection_trace = state.get('_selection_latency', None)
        selection_active = bool(
            selection_trace is not None
            and getattr(selection_trace, "_started", 0.0) > 0.0
            and "T6_event_loop_settled" not in getattr(selection_trace, "_markers", {})
        )
        if selection_active:
            if watched is getattr(self, "timeline", None) and event.type() == QEvent.Type.Paint:
                selection_trace.increment("timeline_paint")
            elif event.type() == QEvent.Type.LayoutRequest:
                selection_trace.increment("layout")
            elif event.type() == QEvent.Type.PolishRequest:
                selection_trace.increment("style_polish")
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            app = QApplication.instance()
            active = app.activeWindow() if app is not None else None
            target_in_page = watched is self or (
                isinstance(watched, QWidget) and self.isAncestorOf(watched)
            )
            if not target_in_page and watched is self.window() and QApplication.focusWidget() is None:
                from .shortcut_registry import normalize
                key = QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
                target_in_page = (not getattr(self, '_review_mode', False)
                                  and self._shortcut_lookup.get(normalize(key)) in {'trim_start', 'trim_end'})
            workspace_window = state.get('panel_layout') and self.panel_layout.view.owns_window(active)
            if workspace_window and isinstance(watched, QWidget):
                target_in_page = watched.window() is active
            active_for_page = active is self.window() or workspace_window or (
                active is None
                and app is not None
                and app.applicationState() == Qt.ApplicationState.ApplicationActive
            )
            watched_is_editor = (
                isinstance(watched, QLineEdit)
            ) or (
                isinstance(watched, QPlainTextEdit)
            ) or isinstance(watched, QAbstractSpinBox) or (
                isinstance(watched, QComboBox) and watched.isEditable()
            )
            if target_in_page and active_for_page and self._save_from_field(event):
                event.accept()
                return True
            if (
                self.isVisible()
                and target_in_page
                and active_for_page
                and not watched_is_editor
                and not self._editing_has_focus()
                and not self._focus_owns_key(QKeySequence(event.keyCombination()).toString(
                    QKeySequence.SequenceFormat.PortableText))
            ):
                from .caption_clipboard import handle_key as caption_key
                if caption_key(self, event):
                    event.accept()
                    return True
                from .studio_translation_edit import handle_key
                if handle_key(self, event):
                    event.accept()
                    return True
                if event.key() == Qt.Key.Key_Escape and self.timeline.cancel_selection_gesture():
                    event.accept()
                    return True
                if (event.key() == Qt.Key.Key_Escape and not event.modifiers() and self.panel_layout.view.only
                        and not self.timeline._clip_drag and not self._studio_ime_composing
                        and not self._native_keys_blocked() and QApplication.activePopupWidget() is None):
                    self.panel_layout.view.restore()
                    event.accept()
                    return True
                if self._review_mode and event.key() == Qt.Key.Key_Escape:
                    self._exit_review()
                    event.accept()
                    return True
                if event.key() == Qt.Key.Key_Escape:
                    # Let an in-progress timeline gesture consume Escape first.
                    self.timeline.cancel_timing_edit()
                    if self.timeline._clip_drag:
                        self.timeline.keyPressEvent(event)
                    self.cue_controller.cancel_selection()
                    event.accept()
                    return True
                sequence = QKeySequence(event.keyCombination()).toString(
                    QKeySequence.SequenceFormat.PortableText
                )
                from .shortcut_registry import normalize
                if (
                    self._shortcut_lookup.get(normalize(sequence)) == "select_all"
                    and self.project
                    and self._cue_list_has_focus()
                ):
                    self._selection_latency.begin()
                if self._dispatch_shortcut_key(sequence, auto_repeat=event.isAutoRepeat(), timestamp=event.timestamp()):
                    event.accept()
                    return True
        return super().eventFilter(watched, event)

    def _save_from_field(self, event) -> bool:
        """Ctrl+S with the caret in a box: what the box holds is taken, as when it is left, then saved.

        The box kept the key for itself, so nothing was saved and nothing said so."""
        from .shortcut_registry import normalize
        field = QApplication.focusWidget()
        key = QKeySequence(event.keyCombination()).toString(QKeySequence.SequenceFormat.PortableText)
        blocked = getattr(self, '_native_keys_blocked', None)
        if (event.isAutoRepeat() or self._shortcut_lookup.get(normalize(key)) != 'save'
                or not isinstance(field, (QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit))
                or not self.isAncestorOf(field)
                or getattr(self, '_studio_ime_composing', False) or callable(blocked) and blocked()):
            return False
        if self._list_inline_editor is not None and self._list_inline_editor.isAncestorOf(field):
            self.save()                          # it takes the text itself, and says why when it cannot
            if not self._list_inline_editor.is_open:
                self._list_inline_editor.table.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        field.clearFocus()
        self.save()
        field.setFocus(Qt.FocusReason.OtherFocusReason)
        return True

    def _settle_panels(self) -> None:
        """The colour page writes a change a moment after the hand lets go. Whatever is asked for next must meet it written."""
        from shiboken6 import isValid
        panel = getattr(self, '_color_panel', None)
        if panel is not None and isValid(panel):
            panel.flush()

    def _show_performance_panel(self) -> None:
        from .studio_performance import StudioPerformanceDialog
        if self._performance_dialog is None:
            self._performance_dialog = StudioPerformanceDialog(self)
        self._performance_dialog.show()
        self._performance_dialog.raise_()
        self._performance_dialog.activateWindow()

    def _cancel_frame_step(self, *, all_pending=False):
        if all_pending:
            self._deferred_frame_step = None
            self._frame_step_boundary_target = None
        cancel = getattr(getattr(self, 'video', None), 'cancel_frame_step', None)
        if callable(cancel):
            cancel(cancel_initial=all_pending)

    def _dispatch_shortcut_key(self, sequence, *, auto_repeat=False, timestamp=0, native=False):
        from .shortcut_registry import normalize, REPEATABLE_COMMANDS
        blocked = getattr(self, '_native_keys_blocked', None)
        if callable(blocked) and blocked():
            return False
        sequence = normalize(sequence)
        command = (getattr(self, '_review_shortcut_lookup', {}).get(sequence)
                   if getattr(self, '_review_mode', False) else None)
        command = command or self._shortcut_lookup.get(sequence)
        if command not in REPEATABLE_COMMANDS:
            self._deferred_frame_step = None
            self._frame_step_boundary_target = None
        if auto_repeat and command not in REPEATABLE_COMMANDS:
            return False
        if (command is not None and not command.startswith('workspace_')
                and getattr(self, '_color_panel', None) is not None):
            self._settle_panels()
        identity = (sequence, int(timestamp))
        if timestamp and getattr(self, '_native_shortcut_claim', None) == identity:
            return True  # The same native MSG must not run again through Qt.
        previous_repeat = getattr(self, '_shortcut_is_repeat', False)
        self._shortcut_is_repeat = bool(auto_repeat)
        try:
            handled = self._dispatch_shortcut_sequence(sequence)
        finally:
            self._shortcut_is_repeat = previous_repeat
        if native and timestamp and handled:
            self._native_shortcut_claim = identity
        return handled

    @staticmethod
    def _focus_owns_key(sequence):
        """A focused widget with ``owns_shortcut`` keeps the keys it answers True for."""
        owns = getattr(QApplication.focusWidget(), 'owns_shortcut', None)
        return callable(owns) and owns(sequence)

    def _dispatch_shortcut_sequence(self, sequence: str) -> bool:
        """One key press → at most one command, from the shared registry.

        Review-mode bindings win while review is on; everything else uses the
        Studio bindings. Contextual commands (select all, style copy/paste,
        edit at playhead) report "not handled" when they do not apply, so the
        key reaches the focused widget instead of doing nothing.
        """
        from .shortcut_registry import normalize
        sequence = normalize(sequence)
        if getattr(self, '_caption_following', False) and (
                sequence.casefold() in {'c', 'shift+c'} or
                getattr(self, '_caption_split_session', None) is not None
                and sequence.casefold() in {'ctrl+z', 'ctrl+y', 'ctrl+shift+z'}):
            return False  # Native dispatch leaves these keys to the bound window.
        if (getattr(self, '_studio_ime_composing', False) and QApplication.focusWidget() is not None
                and not self._editing_has_focus()):
            # The box being composed in is gone without a last input-method event: keys are commands again.
            self._studio_ime_composing = False
        if (getattr(self,"_studio_ime_composing",False)
                or self._editing_has_focus() and not getattr(self, '_subtitle_navigation_text_shortcut', lambda _s: False)(sequence)):
            # Do not record literal typing. Only modified application shortcuts
            # have a meaningful blocked-command diagnostic here. The record
            # must never stop the key from reaching the editor.
            lookup = getattr(self, "_shortcut_lookup", {})
            focus = QApplication.focusWidget()
            # Q / W: once per box, so a report can tell "typed into a box" from "did nothing".
            first_trim = (lookup.get(sequence) in {'trim_start', 'trim_end'}
                          and getattr(self, '_trim_key_typed_into', None) != id(focus))
            if first_trim:
                self._trim_key_typed_into = id(focus)
            if first_trim or "+" in sequence and sequence in lookup:
                from ..diagnostics.event_log import emit
                emit("command.result", result="not_executed", action=lookup[sequence],
                     reason="text_editor_or_ime_owns_command", source="shortcut",
                     focus_widget=type(focus).__name__ if focus is not None else None,
                     project_id=getattr(getattr(self, "project", None), "project_id", None))
            return False
        from .picture_editor_keys import picture_editor_owns
        if picture_editor_owns(self, sequence):
            return False  # a tool on the picture (crop shape, 形状 tools) takes this key through Qt
        if self._focus_owns_key(sequence):
            return False  # the focused list walks with it (the 动效 page's text view)
        source_monitor = getattr(self, 'source_monitor', None)
        if source_monitor is not None and source_monitor.dispatch(sequence):
            return True
        from .caption_clipboard import handle_sequence as caption_sequence
        if caption_sequence(self, sequence):
            return True
        from .studio_translation_edit import handle_sequence
        if handle_sequence(self, sequence):
            return True
        if sequence.casefold() in ("esc","escape") and self.timeline.cancel_selection_gesture():
            return True
        in_review = bool(self._review_mode)
        command_id = None
        if in_review:
            command_id = getattr(self, "_review_shortcut_lookup", {}).get(sequence)
        if command_id is None:
            command_id = self._shortcut_lookup.get(sequence)
        callback = self._command_callbacks.get(command_id or "")
        if callback is None:
            return False
        from .shortcut_registry import BY_ID
        action=BY_ID.get(command_id)
        if action is not None and action.scope=='studio.editor':
            # Only the editor event path owns these keys, never the timeline
            # or another field while a floating draft happens to be open.
            return False
        return self._run_shortcut_callback(command_id, sequence, callback)

    def _run_shortcut_callback(self, command_id, sequence, callback):
        from ..diagnostics.event_log import operation, emit, recorder
        from ..diagnostics.studio_events import page_context
        # Read defensively: recording the command must never stop its dispatch.
        with operation(command_id or "shortcut", source="shortcut",
                       project_id=getattr(getattr(self, "project", None), "project_id", None)):
            emit("command.received", action=command_id, before=page_context(self) if recorder() is not None else None, enabled=True, source="shortcut")
            with self._interaction_runtime_audit.measure(command_id or sequence):
                handled = callback()
            consumed = not (handled is False and command_id in self._CONTEXTUAL_SHORTCUTS)
            emit("command.result", action=command_id, result="completed" if consumed else "not_executed",
                 consumed=consumed, reason="callback_declined" if not consumed else "dispatched", after=page_context(self) if recorder() is not None else None)
        # Only the contextual commands may decline; every other command keeps
        # the historic "key consumed" contract.
        return not (handled is False and command_id in self._CONTEXTUAL_SHORTCUTS)

    _CONTEXTUAL_SHORTCUTS = frozenset({"edit_at_playhead", "select_all", "copy_style", "paste_style", "paste_link"})

    def _shortcut_edit_at_playhead(self):
        if not self.project:
            return False
        focus = QApplication.focusWidget()
        on_timeline = focus is self.timeline or (focus is not None and self.timeline.isAncestorOf(focus))
        remembered = getattr(self, '_caption_canvas_edit_target', None)
        if (not on_timeline and remembered is not None
                and remembered[:2] == (id(self.project), self.session.generation)
                and remembered[2].read(self.project) is not None
                and not self._playhead_overrides_selection(remembered[2].cue_id)):
            # Keep the canvas language layer while its explicit target owns E.
            if self._studio_preferences().get('caption_pause_on_edit', True) is not False:
                self.video.set_paused(True)
            self._open_caption_editor()
        else:
            self._edit_subtitle_at_playhead()
        # 2026-11-20 (user): E opens the card ready to type - caret in the box.
        self._focus_caption_text()
        return True

    def _edit_selected_translation(self) -> bool:
        """E on a selected translation block edits that translation in place.

        2026-10-22 (user): the translation row could only be edited by double
        click. A click on a translation block marks the translation line as
        the selection (``timeline.selected_lane``); E then opens the same
        timeline editor as a double click. Otherwise E keeps following the
        playhead."""
        timeline = getattr(self, "timeline", None)
        if (timeline is None or not getattr(timeline, "bilingual", False)
                or getattr(timeline, "selected_lane", "") != "translation"):
            return False
        cue = timeline._timeline_cue_by_id.get(timeline.selected_id)
        if cue is None:
            return False
        translations = (self.project.generation_metadata or {}).get("translations", {})
        text = str(translations.get(cue.id, "") or "") if isinstance(translations, dict) else ""
        timeline._open_inline_editor(cue, True, text)
        return timeline._inline_editor is not None

    def _shortcut_select_all(self):
        if not self.project:
            return False
        focus = QApplication.focusWidget()
        if focus is self.timeline or (focus and self.timeline.isAncestorOf(focus)):
            self.timeline.select_all_clips()
            return True
        if self._cue_list_has_focus():
            self._select_all_timeline_cues()
            return True
        return False

    def _shortcut_copy_style(self):
        if not (self.project and self.cue_controller.take_current_cue()):
            return False
        self._copy_subtitle_style()
        return True

    def _shortcut_paste_style(self):
        if not (self.project and self.cue_controller.take_current_cue()):
            return False
        self._paste_subtitle_style()
        return True

    def _shortcut_review_play(self):
        self._review_space_pending = False
        self._play_review_context()
        return True

    def _refresh_shortcut_tooltips(self) -> None:
        """Every hint that names a key shows the current binding (2026-10-17: all of them).

        Widgets register through ``_shortcut_tooltip`` while the workspace is
        built; a rebind reinstalls the shortcuts, which lands here. Default
        keys read as before ("剃刀工具 (C)——…").
        """
        targets = getattr(self, "_shortcut_tooltip_targets", [])
        for entry in list(targets):
            try:
                self._apply_shortcut_tooltip(*entry)
            except RuntimeError:
                targets.remove(entry)  # the widget was deleted

    def _shortcut_tooltip(self, widget, template: str, command_ids) -> None:
        """Bind ``widget``'s tooltip to ``template`` filled with the current keys.

        ``command_ids`` is one registry id (``{key}`` in the template) or a
        mapping placeholder -> id for a tooltip naming several keys.
        """
        ids = {"key": command_ids} if isinstance(command_ids, str) else dict(command_ids)
        targets = getattr(self, "_shortcut_tooltip_targets", None)
        if targets is None:
            targets = self._shortcut_tooltip_targets = []
        targets.append((widget, template, ids))
        self._apply_shortcut_tooltip(widget, template, ids)

    def _apply_shortcut_tooltip(self, widget, template: str, ids: dict) -> None:
        bind_text(widget, template, property="toolTip",
                  **{name: self._shortcut_key_text(command_id) for name, command_id in ids.items()})

    def _shortcut_key_text(self, command_id: str):
        """The current key of a Studio command as tooltips and menus name it."""
        from . import shortcut_registry as keys
        key = (getattr(self, "_shortcut_values", None) or {}).get(command_id, "")
        return keys.display(key) if key else tr("未绑定")

    def _clear_review_space(self, generation: int) -> None:
        if generation == self._review_space_generation:
            self._review_space_pending = False

    def _step_priority(self, delta: int) -> None:
        rows = self.cue_model.rowCount()
        if rows <= 0:
            return
        if self._review_mode and (cue := self._cue_lookup.get(self.selected_cue_id)) is not None:
            target = self.cue_model.review_neighbor(cue, delta)
            if target is not None:
                self._select_review_cue_immediately(target.id)
            return
        current = self.cue_model.row_for_cue_id(self.selected_cue_id)
        if current < 0:
            target_row = 0 if delta >= 0 else rows - 1
        else:
            target_row = max(0, min(rows - 1, current + int(delta)))
        cue = self.cue_model.cue_at(target_row)
        if cue is not None:
            self._select_review_cue_immediately(cue.id)

    def _warm_review_neighbors(self, row: int) -> None:
        """Rasterise the next/previous review items' captions before Up/Down."""
        scene = getattr(self, '_caption_scene', None)
        if scene is None or not self.project:
            return
        from ..rendering.caption_scene import active_cues
        times, ids = [], []
        for neighbor in (row + 1, row - 1):
            if 0 <= neighbor < self.cue_model.rowCount():
                cue = self.cue_model.cue_at(neighbor)
                if cue is not None:
                    times.append(cue.start_ms)
                    ids.extend(item.id for item in active_cues(self, cue.start_ms))
        cache = getattr(self, '_caption_playback_cache', None)
        store = getattr(self, '_revision_store', None)
        if cache is not None and store is not None and ids:
            # Render snapshots first (added to, never replacing, the current
            # request); the scene rasterises them once they are ready.
            width, height = getattr(self, '_caption_tick_geometry', None) or self._advanced_preview_size()
            cache.prepare(store.render, tuple(dict.fromkeys(ids)), width, height, merge=True)
        scene.warm_times(times)

    def _editing_has_focus(self) -> bool:
        # Do not rely solely on QApplication.focusWidget(): native child
        # editors have a short None-focus window while Windows IME starts.
        # The floating follower does not claim the keyboard. Actual editor
        # ownership (including native IME's transient null focus) does.
        canvas_editor = getattr(self, "_canvas_editor", None)
        shortcuts = getattr(self, "_shortcut_settings_panel", None)
        if shortcuts is not None and shortcuts.isVisible():
            return True
        if (canvas_editor is not None and canvas_editor.isVisible()
                and not getattr(self, '_caption_following', False)):
            return True
        if getattr(self, '_studio_ime_composing', False) and getattr(self, '_caption_edit_locked', False):
            return True
        timeline_editor = getattr(getattr(self, "timeline", None), "_inline_editor", None)
        if timeline_editor is not None and timeline_editor.isVisible():
            return True
        list_editor = getattr(self, "_list_inline_editor", None)
        if list_editor is not None and list_editor.owns_keyboard():
            return True
        focus = QApplication.focusWidget()
        if focus is not None and getattr(self, '_caption_following', False) and self._caption_window_owns(focus):
            return True
        if focus is None:
            return False
        # 任何本应用窗口（含模态对话框）里的可编辑控件都算"编辑中"：焦点
        # 抢回只针对 mpv/预览子窗口把 Win32 焦点打到 NULL 的场景，绝不针
        # 对用户正在输入的弹窗输入框（颜色选择器 HEX 等，2026-09-20）。
        focus_window = focus.window()
        if focus_window is None:
            return False
        if focus_window.property('ownKeys'):        # 「AI 剪辑」 plays and steps with its own keys
            return True
        if focus_window is not self and not self.isAncestorOf(focus_window):
            if not focus_window.isVisible():
                return False
        from PySide6.QtWidgets import QTextEdit
        if isinstance(focus, QTextEdit):
            return True
        ancestor = focus
        while ancestor is not None:
            if 'WebEngine' in type(ancestor).__name__:
                return True
            ancestor = ancestor.parentWidget()
        return (
            isinstance(focus, QLineEdit)
        ) or (
            isinstance(focus, QPlainTextEdit)
        ) or isinstance(focus, QAbstractSpinBox) or (
            isinstance(focus, QComboBox) and focus.isEditable()
        )

    def _restore_edit_card_focus(self, _previous, current) -> None:
        if getattr(self, '_caption_following', False):
            return
        editor = getattr(self, "_canvas_editor", None)
        app = QApplication.instance()
        closed_popup=False
        if _previous is not None:
            try:
                previous_window=_previous.window()
                closed_popup=previous_window is not self.window() and not previous_window.isVisible()
            except RuntimeError:
                pass
        if (
            current is not None and not closed_popup
            or editor is None
            or not editor.isVisible()
            or app is None
            or app.applicationState() != Qt.ApplicationState.ApplicationActive
            or not self.isVisible()
        ):
            return
        QApplication.setActiveWindow(self.window())
        editor.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _show_shortcut_settings(self) -> None:
        # 2026-10-18 (user): the same entry closes the open panel (asking
        # first about keys changed but not saved).
        if getattr(self, "_shortcut_settings_panel", None) is not None:
            self._request_close_shortcut_settings()
            return
        from .studio_shortcuts import ShortcutSettingsPanel
        previous = (self.context_panel.isVisible(), self.upper_splitter.sizes(), QApplication.focusWidget())
        places = self.panel_layout.state()
        panel = ShortcutSettingsPanel(self._shortcut_values, self.context_stack)
        self._shortcut_settings_panel = panel
        opened_with = dict(panel.values())
        self.context_stack.addWidget(panel)
        self.context_stack.setCurrentWidget(panel)
        self.panel_layout.reveal_tools()
        self.context_expand_button.setChecked(True)

        def finish(save=False):
            if save:
                before = self._shortcut_values
                try:
                    self._shortcut_values = panel.values()
                    panel.profiles.before_save()
                    self._save_shortcut_values()
                    self._install_shortcuts()
                except Exception as exc:
                    self._shortcut_values = before
                    panel.show_message(tr('保存失败：{exc}', exc=exc), 'error')
                    return
            self.context_stack.setCurrentWidget(self.context_drawer)
            self.context_stack.removeWidget(panel)
            self._shortcut_settings_panel = None
            panel.deleteLater()
            self.panel_layout.put_back(places)          # closed, behind the other panel's tab, or open as it was
            if self.upper_splitter.sizes() != previous[1]:
                self.upper_splitter.setSizes(previous[1])
            if previous[2] is not None:
                previous[2].setFocus(Qt.FocusReason.OtherFocusReason)

        def request_close():
            if self._shortcut_settings_panel is not panel:
                return
            if panel.values() != opened_with:
                choice = studio_message_box(
                    self, QMessageBox.Icon.Question, tr('快捷键设置'), tr('快捷键已修改，要保存吗？'),
                    QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                    | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save)
                if choice == QMessageBox.StandardButton.Cancel:
                    return
                if choice == QMessageBox.StandardButton.Save:
                    from . import shortcut_registry
                    if shortcut_registry.blocking_conflicts(panel.values()):
                        panel.show_message(tr('还有快捷键冲突，请先处理再保存。'), 'error')
                        return
                    finish(True)
                    return
            finish(False)

        self._request_close_shortcut_settings = request_close
        panel.accepted.connect(lambda: finish(True))
        panel.rejected.connect(lambda: finish(False))
        panel.close_requested.connect(request_close)

    def _tool_button(self, icon_name: str, tooltip: str, slot, shortcut=None) -> QToolButton:
        button = QToolButton()
        button.setObjectName("studioTool")
        install_themed_icon(button, icon_name)
        button.setIconSize(QSize(24, 24))
        button.setMinimumSize(QSize(32, 32))
        button.setProperty('commandSource', tooltip)
        if shortcut:
            self._shortcut_tooltip(button, tooltip, shortcut)  # names the current key(s)
        else:
            bind_text(button, tooltip, property='toolTip')
        if slot is not None:
            button.clicked.connect(slot)
        return button

    @staticmethod
    def _toolbar_divider() -> QFrame:
        divider = QFrame()
        divider.setObjectName("toolbarDivider")
        divider.setFrameShape(QFrame.Shape.NoFrame)
        return divider

    def _window_control(self, icon_name: str, tooltip: str, slot, *, close: bool = False) -> QToolButton:
        """Studio-local chrome remains available while the global header is hidden."""
        button = QToolButton()
        button.setObjectName("studioWindowControlClose" if close else "studioWindowControl")
        button.setAutoFillBackground(False)
        button.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        install_themed_icon(button, icon_name, "window_control")
        button.setIconSize(QSize(13, 13))
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def _toggle_window_maximized(self) -> None:
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()
        self._sync_window_controls()

    def _sync_window_controls(self) -> None:
        if not hasattr(self, "studio_maximize_button"):
            return
        maximized = self.window().isMaximized()
        install_themed_icon(
            self.studio_maximize_button,
            "fa5s.compress-alt" if maximized else "fa5s.square",
            "window_control",
        )
        (bind_text(self.studio_maximize_button, '还原窗口', property='toolTip') if maximized else bind_text(self.studio_maximize_button, '最大化', property='toolTip'))

    def _begin_list_inline_edit(self, index: QModelIndex) -> None:
        if not (index.isValid() and index.column() == 3):
            return
        cue_id = str(self.cue_model.data(index, Qt.ItemDataRole.UserRole) or "")
        if not cue_id:
            return
        layer = None
        table = getattr(self, "cue_table", None)
        delegate = getattr(self, "cue_reading_delegate", None)
        pos = getattr(table, "_last_double_click_pos", None)
        if table is not None:
            table._last_double_click_pos = None
        if table is not None and getattr(table, "reading", False) and delegate is not None and pos is not None:
            from PySide6.QtWidgets import QStyleOptionViewItem
            option = QStyleOptionViewItem()
            option.rect = table.visualRect(index)
            option.font = table.font()
            if delegate.hit_action_button(option, self.cue_model, index.row(), pos):
                return
            layer = delegate.hit_edit_layer(option, index, pos)
        elif self.cue_model.project is not None and 0 <= index.row() < self.cue_model.rowCount():
            cue = self.cue_model.cue_at(index.row())
            layer = "translation" if self.cue_model.editing_translation(cue) else "original"
        if layer in {"original", "translation"} and not getattr(self, "_review_mode", False):
            # 2026-12-09: a double-click edits the caption right in its list
            # row; the canvas card stays for canvas clicks, the button and E.
            from .cue_list_inline_edit import begin_list_inline_edit
            if begin_list_inline_edit(self, cue_id, layer):
                return
        self.select_cue(cue_id)
        if layer in {"original", "translation"}:
            self._syncing_layer_from_table = True
            try:
                self.timeline.set_subtitle_layer(layer)
            finally:
                self._syncing_layer_from_table = False
            self._open_caption_editor(cue_id, layer)
        else:
            self._begin_canvas_inline_edit()

    def _begin_list_enter_edit(self) -> None:
        if getattr(self, "_review_mode", False) or not self.project:
            return
        index = self.cue_table.currentIndex()
        if not index.isValid() or not (0 <= index.row() < self.cue_model.rowCount()):
            return
        cue = self.cue_model.cue_at(index.row())
        layer = "translation" if self.cue_model.editing_translation(cue) else "original"
        self.select_cue(cue.id)
        self._syncing_layer_from_table = True
        try:
            self.timeline.set_subtitle_layer(layer)
        finally:
            self._syncing_layer_from_table = False
        self._open_caption_editor(cue.id, layer)

    def _retranslate_single_cue(self, cue_id: str) -> None:
        from .translation_actions import translate_selected
        translate_selected(self, cue_id=cue_id)

    def _context_card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("contextCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(11, 9, 11, 10)
        card_layout.setSpacing(7)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        card_layout.addWidget(heading)
        return card, card_layout

    def _update_editor_compactness(self) -> None:
        if not hasattr(self, "center_splitter"):
            return
        width = self.center_splitter.width()
        if self._editor_compact_mode is None:
            compact = width < 930
        elif self._editor_compact_mode:
            compact = width < 970
        else:
            compact = width < 900
        visibility = tuple(self._editor_field_visibility.values())
        if (
            compact == self._editor_compact_mode
            and visibility == self._editor_compact_visibility
        ):
            return
        self._editor_compact_mode = compact
        self._editor_compact_visibility = visibility
        self.editor_title.setVisible(not compact)
        self.editor_fields.setSpacing(2 if compact else 5)
        bind_text(self.speaker_label, "角色" if compact else "说话人")
        self.start_label.setVisible(not compact and self._editor_field_visibility["start"])
        self.duration_label.setVisible(not compact and self._editor_field_visibility["duration"])
        bind_text(self.start_label, '开始')
        bind_text(self.duration_label, '时长')
        self.speaker.setMinimumWidth(70 if compact else 104)
        self.speaker.setMaximumWidth(84 if compact else 150)
        self.start_ms.setPrefix(tr("始 ") if compact else "")
        self.duration_ms.setPrefix(tr("长 ") if compact else "")
        bind_text(self.start_ms, '开始时间', property='toolTip')
        bind_text(self.duration_ms, '时长', property='toolTip')
        for spin in (self.start_ms, self.duration_ms):
            spin.setMinimumWidth(112)
            spin.setMaximumWidth(120 if compact else 138)
        bind_text(self.mono_button, "单" if compact else "单语")
        bind_text(self.bilingual_button, "双" if compact else "双语")

    def _update_cue_table_layout(self) -> None:
        table = getattr(self, "cue_table", None)
        if table is None:
            return
        responsive = getattr(table, "apply_responsive_layout", None)
        if callable(responsive):
            responsive()

    def _update_context_tab_labels(self) -> None:
        drawer = getattr(self, "context_drawer", None)
        if drawer is None:
            return
        tabbar = drawer.tabBar()
        tabbar.setElideMode(Qt.TextElideMode.ElideNone)
        tabbar.setUsesScrollButtons(True)
        labels = ("AI设计", "样式", "动效", "视频", "剪辑助手", "素材")
        full = labels
        self._context_tab_mode = 'full'
        if drawer.property('tabMode') != 'full':
            drawer.setProperty('tabMode', 'full')
        # 2026-12-08: every divider step resizes the drawer and lands here. The labels are
        # fixed, so rewrite them (and re-flow the tool selector, which follows its own
        # width by itself) only when a text actually changed, e.g. a language switch.
        changed = False
        for index, label in enumerate(labels):
            if index >= drawer.count():
                break
            text = tr(label)
            if drawer.tabText(index) != text:
                drawer.setTabText(index, text)
                changed = True
            if drawer.tabToolTip(index) != tr(full[index]):
                drawer.setTabToolTip(index, tr(full[index]))
                changed = True
        selector = getattr(self, 'context_tools', None)
        key = (drawer.count(), drawer.currentIndex())
        if selector is not None and (changed or self.__dict__.get('_context_tab_sync_key') != key):
            self._context_tab_sync_key = key
            selector.sync()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_studio_compact_commands"):
            self._sync_navigation_chrome()
        self._update_editor_compactness()
        self._update_cue_table_layout()
        drawer = getattr(self, "context_drawer", None)
        if drawer is not None:
            self._update_context_tab_labels()
        if hasattr(self, "position_overlay") and self.position_overlay.isVisible():
            self.position_overlay.sync_to_video(self.video)
            self._sync_transform_visual_overlay()
        if getattr(self, "_review_mode", False):
            QTimer.singleShot(0, self, self._refresh_review_summary_strip)
        if hasattr(self, "studio_empty"):
            # workspace_host's StackAll layout owns both page rectangles.
            if self.project is None and not getattr(self, "_hub_refresh_pending", False):
                self._hub_refresh_pending = True
                def refresh_hub() -> None:
                    self._hub_refresh_pending = False
                    if self.project is None:
                        self._refresh_studio_empty_state(rescan=False)
                QTimer.singleShot(0, self, refresh_hub)

    def _show_teach_hint(self, key: str) -> None:
        if self.project is None:
            return
        messages = {
            "studio": "Space：播放 / 暂停    Q / W：把播放头前 / 后的片段波纹剪掉    双击时间轴字幕：定位句首",
            "razor": "C：剃刀（移动鼠标看切分预览，点击切开，Esc 取消）    V：返回选择",
            "priority_review": "Enter：确认并继续    Space：重听    Ctrl+Shift+R：重新识别    E：编辑",
        }
        if key not in messages or key in self._session_teach_hints or not self._teach_hints.should_show(key):
            return
        # Written on the store's worker: the file write and fsync were up to
        # 0.5 s on the GUI thread while a project opened (2026-11-19).
        try:
            self._teach_hints.mark_shown(key, background=True)
        except OSError:
            pass
        self._session_teach_hints.add(key)
        bind_text(self.teach_text, messages[key])
        self.teach_banner.show()

    def show_project_hub(self, *, skip_dirty_guard: bool = False) -> bool:
        return self.project_controller.show_project_hub(skip_dirty_guard=skip_dirty_guard)

    def _reset_studio_layout_preferences(self) -> None:
        if self.project:
            self.project.studio_state.pop("layout", None)
        self.panel_layout.use('default')

    def _properties_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)
        heading = QLabel("当前字幕属性")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        card, card_layout = self._context_card("字幕信息")
        self.property_speaker = QLabel("说话人：-")
        self.property_timing = QLabel("字幕：-")
        self.property_style = QLabel("样式：-")
        for label in (self.property_speaker, self.property_timing, self.property_style):
            label.setWordWrap(True)
            label.setObjectName("contextValue")
            card_layout.addWidget(label)
        layout.addWidget(card)
        layout.addStretch(1)
        return panel

    def _populate_speakers(self) -> None:
        return self.project_controller._populate_speakers()

    def selected_cue_ids(self) -> list[str]:
        return self.cue_controller.selected_cue_ids()

    def _timeline_selection_changed(self, cue_ids) -> None:
        return self.cue_controller.timeline_selection_changed(cue_ids)

    def _smart_align_current(self) -> None:
        return self.cue_controller.smart_align_current()

    def _smart_align_selected(self) -> None:
        return self.cue_controller.smart_align_selected()

    def _toggle_loop_current(self) -> None:
        if self._loop_enabled:
            self._stop_current_cue_loop('toggle')
            return
        cue_id = self.cue_controller.current_cue_id()
        cue = (self.timeline._timeline_cue_by_id.get(cue_id) or self._cue_lookup.get(cue_id)
               if self.project and cue_id else None)
        if cue is None:
            self.loop_cue_button.setChecked(False)
            return
        self._loop_cue_id = cue.id
        self._loop_region_ms = loop_region(cue, duration_ms=timeline_duration_ms(self.project))
        self._loop_enabled = True
        self.loop_cue_button.setChecked(True)
        self._studio_trace('CUE_LOOP_STARTED', cue_id=cue.id, region_ms=self._loop_region_ms)
        self._seek(self._loop_region_ms[0] / 1000.0)
        self._show_studio_hint(tr('循环试听 {value0} - {value1}', value0=_format_ms(self._loop_region_ms[0]), value1=_format_ms(self._loop_region_ms[1])))

    def _show_studio_hint(self, message: str) -> None:
        if hasattr(self, "save_state"):
            bind_text(self.save_state, message)

    def _open_speaker_manager(self) -> None:
        if not self.project:
            studio_message_box(self, QMessageBox.Icon.Information, tr('说话人管理'), tr('请先打开字幕工程。'))
            return
        recovery = self.project.generation_metadata.get('speaker_recovery') or {}
        if not self.project.speakers and not any(role == 'ignore' for role in recovery.get('roles', {}).values()):
            studio_message_box(self, QMessageBox.Icon.Information, tr('说话人管理'), tr('当前工程没有可管理的说话人。'))
            return
        dialog = SpeakerManagerDialog(self, defer_board=True)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _open_find_replace(self) -> None:
        self._open_find_replace_with('')

    def _prepare_find_dialog(self):
        dialog = getattr(self, '_find_dialog', None)
        if dialog is None:
            from .studio_find_replace import FindReplaceDialog

            dialog = getattr(self, '_preparing_find_dialog', None)
            if dialog is None:
                dialog = FindReplaceDialog(self, self, defer_project=True)
            else:
                self._preparing_find_dialog = None
                dialog.finish_preparation()
            self._install_find_dialog(dialog)
        return dialog

    def _prewarm_find_dialog(self):
        if (self._close_requested or getattr(self, '_find_dialog', None) is not None
                or getattr(self, '_preparing_find_dialog', None) is not None):
            return
        from .studio_find_replace import FindReplaceDialog

        self._preparing_find_dialog = FindReplaceDialog(
            self, self, defer_project=True, prepare_in_slices=True)
        self._advance_find_preparation()

    def _advance_find_preparation(self):
        dialog = getattr(self, '_preparing_find_dialog', None)
        if dialog is None:
            return
        if self._close_requested:
            self._preparing_find_dialog = None
            dialog.deleteLater()
        elif not getattr(self.video, "_paused", True):
            # The pause signal resumes the hidden form. No polling while a
            # film plays, and explicit Ctrl+F still owns the existing form.
            self._find_preparation_waiting = True
        elif (getattr(self.video, "_startup_play_requested", False)
              or getattr(self.video, "playback_intended", False)
              or getattr(getattr(self, "_cut_preview", None), "pending_start", None) is not None
              or perf_counter() - getattr(self, '_last_editor_input', 0.0) < .15):
            # Building the hidden search form can polish a whole Qt subtree.
            # Explicit Ctrl+F can still finish it synchronously at any time.
            QTimer.singleShot(150, self, self._advance_find_preparation)
        elif dialog.advance_preparation():
            self._preparing_find_dialog = None
            self._install_find_dialog(dialog)
        else:
            QTimer.singleShot(1, self, self._advance_find_preparation)

    def _install_find_dialog(self, dialog):
        dialog.ensurePolished()
        dialog._fit_height(preparing=True)
        dialog._place_search_panel()
        dialog.winId()
        self._find_dialog = dialog

    def _open_find_replace_with(self, find_text: str = '') -> None:
        if not self.project:
            studio_message_box(self, QMessageBox.Icon.Information, tr('批量替换'), tr('请先打开字幕工程。'))
            return
        from ..playback.playback_gc_budget import note_gui_interaction
        note_gui_interaction()
        self._cancel_frame_step(all_pending=True)
        self._prepare_find_dialog().present(find_text)

    def _open_ai_cleanup(self) -> None:
        if not self.project:
            studio_message_box(self, QMessageBox.Icon.Information, tr('AI 清理'), tr('请先打开字幕工程。'))
            return
        from .studio_find_replace import AiCleanupDialog

        AiCleanupDialog(self, self).exec()

    def _speaker_structure_changed(self) -> None:
        return self.cue_controller.speaker_structure_changed()

    def select_cue(self, cue_id: str, *, hydrate: bool = True) -> None:
        if self._review_mode and self.cue_model.review_anchor_id != str(cue_id or ''):
            self.cue_model.move_review_anchor(str(cue_id or ''))
        return self.cue_controller.select_cue(cue_id, hydrate=hydrate)

    def _changed(self) -> None:
        return self.cue_controller.changed()

    def _sequence_changed(self, before=None, after=None, *, _from_delta: bool = False) -> None:
        """Refresh a structural edit while preserving editing context.

        Structural commands keep the original media resident in mpv.  The
        playhead is translated through source time, and the current viewport is
        restored verbatim instead of being reset by a media reload.
        """
        playhead = int(self.timeline.playhead_ms)
        visible_start = int(self.timeline.visible_start_ms)
        visible_duration = int(self.timeline.visible_duration_ms)
        mapped_ms = playhead
        mapped_segment_id = ""
        source_before = None
        source_after = None
        if before is not None and after is not None:
            from ..timeline.studio_sequence_mapper import map_playhead_between_sequences

            source_before = timeline_to_source(before, playhead)
            mapped = map_playhead_between_sequences(before, after, playhead)
            if mapped is not None:
                mapped_ms = mapped.timeline_ms
                mapped_segment_id = mapped.segment_id
            mapped_ms = min(max(0, mapped_ms), timeline_duration_ms(self.project))
            source_after = timeline_to_source(after, mapped_ms)
        component_started = perf_counter()
        cues_changed = (not _from_delta and self.project is not None
                        and list(self._cue_lookup.values()) != list(read_cues(self.project)))
        if cues_changed and not _from_delta:
            self.cue_controller.model_changed()
        elif not _from_delta:
            bind_text(self.save_state, translate('未保存', current_language()))
            self._schedule_autosave()
        self._interaction_runtime_audit.add_component(
            "model_update_ms", (perf_counter() - component_started) * 1000.0
        )
        # Structural edits are model-only actions. A repaint may expose a new
        # thumbnail position, but must not start ffmpeg as an edit side effect.
        component_started = perf_counter()
        self.timeline.thumbnail_requests_enabled = False
        self._refresh_edit_playback_state()
        if _from_delta:
            self._sequence_playback_revision = (id(self.project), self.project._studio_state_runtime.revision)
        # The timeline subscriber rebuilds its index *after* this callback.
        # An expanding edit may already need a point beyond the old bound.
        # Publish the committed extent first, keeping normal seek clamping.
        if self.timeline.project is self.project and mapped_ms > self.timeline._duration_ms():
            self.timeline._refresh_project_extent()
        self.timeline.set_visible_window(visible_start, visible_duration)
        self.timeline.set_playhead(mapped_ms)
        # A speed change remaps the clock, not the user's edit targets.
        # The subscriber already dropped deleted clips. If the ordered
        # sources survived unchanged, keep the live selection (even empty)
        # rather than replaying a selection captured before an undo/redo.
        keep_selection = (
            _from_delta and before is not None and after is not None
            and getattr(self.timeline, 'project', None) is self.project
            and before.source_path == after.source_path
            and len(before.segments) == len(after.segments)
            and all(a.id == b.id and a.source_path == b.source_path
                    and a.source_in_ms == b.source_in_ms and a.source_out_ms == b.source_out_ms
                    for a, b in zip(before.segments, after.segments))
        )
        if not keep_selection:
            if mapped_segment_id:
                self.timeline.selected_segment_id = mapped_segment_id
                self.timeline.selected_segment_ids = {mapped_segment_id}
            else:
                self.timeline.selected_segment_id = ""
                self.timeline.selected_segment_ids.clear()
        # Structural V1 edits only alter the video lane and the playhead. Keep
        # subtitle tracks/waveform out of the dirty region.
        self.timeline.update(self.timeline._video_track_rect().toAlignedRect())
        # A speed change can retain exactly the same source sample. A paused
        # decoder then owes us no tick, so publish the new project readout now.
        text = format_timeline_timecode(mapped_ms)
        self.position_label.setText(text)
        if not self.timecode_input.hasFocus() and self.timecode_input.text() != text:
            self.timecode_input.setText(text)
        duration = timeline_duration_ms(self.project) if self.project else 0
        self._sync_timeline_duration_label(duration)
        if source_before is not None and source_after is not None and source_before.source_ms == source_after.source_ms:
            self._shown_playhead_ms = mapped_ms
        if duration:
            self.position_slider.setValue(round(mapped_ms * 1000 / duration))
        self._interaction_runtime_audit.add_component(
            "timeline_update_ms", (perf_counter() - component_started) * 1000.0
        )
        if not getattr(self, '_defer_clip_edit_seek', False) and (
            source_before is None
            or source_after is None
            or source_before.source_ms != source_after.source_ms
        ):
            component_started = perf_counter()
            self._seek(mapped_ms / 1000.0)
            self._interaction_runtime_audit.add_component(
                "mpv_ipc_ms", (perf_counter() - component_started) * 1000.0
            )
        # 2026-09-19：结构编辑（剃刀分割等）会触发 mpv/预览子窗口操作，原生
        # 子窗口可能把 Win32 焦点打到 NULL——Qt activeWindow=None 后 eventFilter
        # 与 native 键桥全部停摆，空格/保存/撤销静默失效（真机复现）。编辑完
        # 成即收回键盘焦点；文本编辑中不打扰。
        self._reclaim_window_focus()

    def _reclaim_window_focus(self) -> None:
        """Best-effort keyboard-focus reclamation after native child churn.

        activateWindow() alone is throttled by the Windows foreground lock;
        pair it with a Qt-level activeWindow fix and, when Win32 focus is
        NULL (no window owns it), a direct SetFocus on our own window.
        """
        try:
            from PySide6.QtWidgets import QApplication as _QApp

            window = self.window()
            if (
                _QApp.activeWindow() is window
                or self.panel_layout.view.owns_window(_QApp.activeWindow())
                or not window.isVisible()
                or self._editing_has_focus()
            ):
                return
            _QApp.setActiveWindow(window)
            window.raise_()
            window.activateWindow()
            if os.name == "nt":
                import ctypes

                user32 = ctypes.windll.user32
                if not user32.GetFocus():
                    user32.SetFocus(int(window.winId()))
        except Exception:
            pass

    def _undo_interactive(self) -> None:
        from .timeline_file_drop import withdraw as withdraw_drop
        self._settle_panels()
        with self._interaction_runtime_audit.measure("Undo"):
            # A drag still held down is the last thing that was asked for: drop it, like Esc, not the step before it.
            if self.timeline.cancel_selection_gesture(interrupted=True):
                return
            # An edit still being prepared is the last thing that was asked for. Taking back the step before it
            # and then writing the late one on top would lose that step for good.
            if withdraw_drop(self) or any(owner is not None and owner.withdraw() for owner in (
                    getattr(self, "layer_cards", None), getattr(self, "canvas_background", None),
                    getattr(self, "caption_transform_panel", None),
                    getattr(getattr(self, "style_controller", None), "_bulk_application", None))):
                bind_text(self.save_state, '已取消还没完成的这一步')
                return
            self.undo_stack.undo()

    def _redo_interactive(self) -> None:
        self._settle_panels()
        with self._interaction_runtime_audit.measure("Redo"):
            self.undo_stack.redo()

    def _cue_changed(
        self,
        cue_id: str,
        *,
        timing: bool = False,
        columns: tuple[int, ...] | None = None,
    ) -> None:
        return self.cue_controller.cue_changed(cue_id, timing=timing, columns=columns)

    def _refresh_selected_cue_properties(self, cue: StudioCue) -> None:
        if hasattr(self, "property_speaker"):
            bind_text(self.property_speaker, '说话人：{value0}', value0=_speaker_name(self.project, cue.speaker_id))
            bind_text(self.property_timing, '字幕：{value0}  /  {value1}', value0=_format_ms(cue.start_ms), value1=_format_ms(cue.end_ms - cue.start_ms))
            bind_text(self.property_style, '样式：{value0}  ·  动效：{value1}', value0=cue.style_id, value1=cue.effect_id)

    def _sync_selected_cue_advanced(self, recipe_payload) -> None:
        if isinstance(recipe_payload, Mapping) and recipe_payload and route_recipe(recipe_payload).engine == "remotion":
            self._load_advanced_motion_controls(recipe_payload)
        elif hasattr(self, "advanced_cue_overlay"):
            self._revoke_advanced_preview(reason="native_route")

    def _revoke_advanced_preview(self, *, reason: str = "native_route") -> int:
        """Invalidate all Advanced work before Native can become foreground.

        A route switch must retire both the visible canvas and any queued or
        running Fidelity request.  The worker may still finish, but its
        generation/identity contract can no longer match the revoked state.
        """
        # Web-live has its own worker/session, independent of Fidelity state.
        # Retire it first so queued frames cannot re-publish after this revoke.
        self._stop_web_live_preview(reason)
        state = self._advanced_preview_state
        already_revoked = bool(
            state.identity is None
            and getattr(self, "_advanced_preview_snapshot", None) is None
            and getattr(self, "_advanced_preview_pending_job", None) is None
            and getattr(self, "_advanced_preview_pending_payload", None) is None
            and getattr(self, "_advanced_canvas_source_kind", "none") == "none"
            and not bool(getattr(self, "advanced_cue_overlay", None) and self.advanced_cue_overlay.isVisible())
            and not bool(getattr(self, "video", None) and self.video.ADVANCED_OVERLAY_ID
                         in self.video.active_compositor_overlay_ids())
        )
        if already_revoked:
            return int(state.generation)
        timer = getattr(self, "_advanced_preview_timer", None)
        if timer is not None:
            timer.stop()
        condition = getattr(self, "_advanced_preview_condition", None)
        if condition is not None:
            with condition:
                self._advanced_preview_pending_job = None
                condition.notify_all()
        else:
            self._advanced_preview_pending_job = None
        self._advanced_preview_pending_payload = None
        self._advanced_preview_pending_force = False
        self._advanced_preview_expected_key = ""
        generation = state.invalidate_current()
        self._advanced_preview_generation = generation
        state.identity = None
        state.fallback()
        self._advanced_preview_snapshot = None
        self._advanced_cue_pixmap = QPixmap()
        self._advanced_canvas_source_kind = "none"
        self._advanced_active_cue_id = ""
        canvas = getattr(self, "advanced_cue_overlay", None)
        if canvas is not None:
            # This is an explicit route revocation while the cue may still be
            # inside its time range. Retire its lifecycle before hideEvent, or
            # the active-cue guard rejects removal and native ASS stays muted.
            canvas.set_overlay_lifecycle_context(reason=reason, cue_active=False)
            canvas.revoke_publication()
            canvas.hide()
        self._studio_trace(
            "ADVANCED_REVOKE",
            reason=str(reason),
            generation=generation,
            cue_id=getattr(self, "_advanced_visual_owner_cue_id", ""),
        )
        return generation

    def _sync_loop_region_after_cue_change(self, cue_id: str) -> None:
        if self._loop_enabled and cue_id == self._loop_cue_id and self.project:
            cue = self.timeline._timeline_cue_by_id.get(cue_id) or self._cue_lookup.get(cue_id)
            if cue is None:
                self._stop_current_cue_loop('cue_removed')
            else:
                self._loop_region_ms = loop_region(cue, duration_ms=timeline_duration_ms(self.project))

    def _studio_speaker_name(self, speaker_id: str) -> str:
        return _speaker_name(self.project, speaker_id)

    def _queue_caption_presentation(self, *, advanced=False, force=False, owner_reason=None):
        if owner_reason: self._caption_owner_refresh=(self.project,owner_reason)
        timer = getattr(self,'_caption_presentation_timer',None)
        if timer is None:
            timer = self._caption_presentation_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._flush_caption_presentation)
        previous = getattr(self,'_caption_presentation_request',None)
        same = previous and previous[0] is self.project
        self._caption_presentation_request = (self.project,advanced or bool(same and previous[1]),force or bool(same and previous[2]))
        if not timer.isActive() or timer.interval():
            timer.start(0)

    def _flush_caption_presentation(self):
        project, advanced, force = self._caption_presentation_request
        self._caption_presentation_request=None
        if project is None or self.project is not project or self._close_requested: return
        if advanced: self._activate_selected_advanced_if_needed(force=force)
        owner=self.__dict__.pop("_caption_owner_refresh",None)
        if owner and owner[0] is project:
            self.ensure_active_subtitle_renderer(reason=owner[1])
        else:
            self._present_caption_scene()

    def _schedule_render_refresh(self, cue_id: str = "") -> bool:
        """Queue preview refresh and report whether a caption scene was requested."""
        if getattr(self,'_review_fast_select',False):
            self._preview_timer.start()
            return False
        if cue_id and cue_id == self.selected_cue_id:
            cue = self._cue_lookup.get(cue_id)
            if cue is not None and hasattr(self, "position_overlay"):
                self.position_overlay.set_text(cue.text)
                self.position_overlay.sync_to_video(self.video)
                self._sync_transform_visual_overlay()
                self._overlay_cue_id = cue.id
        if cue_id and getattr(getattr(self, 'cue_controller', None), '_timeline_commit', None) == cue_id:
            # Opening media calls start(0), which also overwrites QTimer's
            # interval. Keep the visible scene immediate below, but coalesce
            # whole-document ASS preparation across a burst of text edits.
            self._preview_timer.start(80)
        elif not self._preview_timer.isActive():
            self._preview_timer.start()
        # Independent/bilingual captions are owned by CaptionScene, so an ASS
        # reload alone cannot refresh their paused pixels. Request this revision
        # now; the existing cache-ready signal publishes the completed scene.
        self._queue_caption_presentation()
        return True

    def _flush_deferred_updates(self) -> None:
        if not self.project:
            return
        summary_pending = bool(getattr(self, '_cue_summary_pending', False)
                              or self._qc_full_scan_pending or self._pending_qc_cue_ids)
        splice_summary = self.__dict__.pop('_review_splice_summary_pending', False)
        store = getattr(self,'_revision_store',None)
        # A local splice must publish its new IDs to the risk cache before
        # the summary reads it. Keep unbounded context builds off the UI.
        from ..projects.document_read import read_records_only
        local_qc = (not self._qc_full_scan_pending and 0 < len(self._pending_qc_cue_ids) <= 64
                    and hasattr(self.project, '_qc_result')
                    and len(read_records_only(self.project)) <= self._QC_SCAN_CHUNK)
        if ((self._qc_full_scan_pending or self._pending_qc_cue_ids)
                and not local_qc and store is not None and store.project is self.project):
            self._qc_full_scan_pending=False
            self._pending_qc_cue_ids.clear()
            self._cue_summary_pending=False
            if bool(read_cues(self.project)) == self.cue_zero_state.isVisibleTo(self):
                self._refresh_cue_list_summary()    # the first caption came or the last one went: no wait for the check
            self._queue_review_publication()
            return
        if self._qc_full_scan_pending:
            self._refresh_review_risks()
        elif self._pending_qc_cue_ids:
            self._refresh_review_risks(cue_ids=set(self._pending_qc_cue_ids))
        if summary_pending and self.cue_model.filter_status in {"priority", "critical"}:
            self.cue_model.refresh()
        if summary_pending or splice_summary:
            self._cue_summary_pending = False
            self._refresh_cue_list_summary()

    def _text_changed(self) -> None:
        return self.cue_controller.text_changed()

    def _commit_manual_term_learning(self, cue_id: str | None = None) -> None:
        return self.cue_controller.commit_manual_term_learning(cue_id)

    def _translation_changed(self) -> None:
        return self.cue_controller.translation_changed()

    def _speaker_changed(self, _index: int) -> None:
        return self.cue_controller.speaker_changed(_index)

    def _timing_fields_changed(self) -> None:
        return self.cue_controller.timing_fields_changed()

    def _push_timing(self, cue_id: str, start: int, end: int) -> None:
        return self.cue_controller.set_timing(cue_id, start, end)

    def _timeline_timing_changed(self, cue_id: str, start: int, end: int) -> None:
        return self.cue_controller.timeline_timing_changed(cue_id, start, end)

    def _add_subtitle_at_playhead(self) -> None:
        return self.cue_controller.add_subtitle_at_playhead()

    def _timeline_speaker_changed(self, cue_id: str, _old_speaker: str, new_speaker: str) -> None:
        return self.cue_controller.timeline_speaker_changed(cue_id, _old_speaker, new_speaker)

    def _timeline_text_edited(self, cue_id: str, translation: bool, value: str) -> None:
        return self.cue_controller.timeline_text_edited(cue_id, translation, value)

    def _nudge(self, delta: int) -> None:
        return self.cue_controller.nudge(delta)

    def _set_timeline_tool(self, mode: str) -> None:
        from .object_mask_tool import set_mask_tool
        if mode == "object_mask" and set_mask_tool(self, True):
            # The timeline itself keeps selecting clips while the picture takes the mask drags.
            self.timeline.set_tool_mode("selection")
            for button in (self.selection_tool_button, self.razor_tool_button, self.track_forward_tool_button,
                           getattr(self, "merge_tool_button", None)):
                if button is not None:
                    button.setChecked(False)
            return
        mode = mode if mode in {"razor", "merge", "track_forward"} else "selection"
        set_mask_tool(self, False)
        self.timeline.set_tool_mode(mode)
        self.selection_tool_button.setChecked(mode == "selection")
        self.razor_tool_button.setChecked(mode == "razor")
        self.track_forward_tool_button.setChecked(mode == "track_forward")
        merge_button = getattr(self, "merge_tool_button", None)
        if merge_button is not None:
            merge_button.setChecked(mode == "merge")
        if mode == "razor":
            self._show_teach_hint("razor")

    def _toggle_timeline_snap(self, enabled: bool) -> None:
        self.timeline.set_snap_enabled(bool(enabled))
        if self.project:
            self._schedule_autosave()

    def _go_to_timecode(self) -> None:
        milliseconds = parse_timeline_timecode(
            self.timecode_input.text() if hasattr(self, "timecode_input") else ""
        )
        if milliseconds is None:
            if hasattr(self, "timecode_input"):
                bind_text(self.timecode_input, '时间码格式：mm:ss.ms 或 hh:mm:ss.ms', property='toolTip')
            return
        duration = timeline_duration_ms(self.project) if self.project else 0
        milliseconds = min(max(0, milliseconds), max(0, int(duration or milliseconds)))
        if hasattr(self, "timecode_input"):
            self.timecode_input.setText(format_timeline_timecode(milliseconds))
            if self.timecode_input.hasFocus():
                self.timeline.setFocus(Qt.FocusReason.OtherFocusReason)
        # A typed time is a wish to go there, also when the playhead already stands on it and the view was moved away.
        self._shown_playhead_ms = None
        self._seek(milliseconds / 1000.0)
        view = self.timeline
        if not view.visible_start_ms <= milliseconds <= view.visible_start_ms + view.visible_duration_ms:
            view.reveal_playhead(milliseconds, force=True)

    def _merge_pair_clicked(self, prior_cue_id: str, clicked_cue_id: str) -> None:
        """Merge tool two-click semantics: first click selects the anchor,
        second click on another cue merges the pair (adjacent in time order)."""
        if not prior_cue_id or prior_cue_id == clicked_cue_id:
            return
        return self.cue_controller.merge_pair(prior_cue_id, clicked_cue_id)

    def _trim_to_playhead(self, edge: str) -> None:
        return self.cue_controller.trim_to_playhead(edge)

    def _split_at(self, cue_id: str, split_ms: int) -> None:
        return self.cue_controller.split_at(cue_id, split_ms)

    def _split_current(self) -> None:
        return self.cue_controller.split_current()

    def _open_text_split(self, cue_id: str) -> None:
        return self.cue_controller.open_text_split(cue_id)

    def _merge_next(self) -> None:
        return self.cue_controller.merge_next()

    def _translate_selected(self, *, merge=False) -> None:
        from .translation_actions import translate_selected
        from ..app.newbie_tasks import mark
        mark('translate')
        translate_selected(self, merge=merge)

    def _match_frame(self, clip_id='', time_ms=None):
        from .studio_source_monitor import match_frame
        return match_frame(self, clip_id, time_ms)

    def _apply_default_transition(self,media):
        from .studio_transition_ui import apply_default
        apply_default(self,media,from_clip=True)

    def _move_selected_clip_group(self,selection,delta):
        from ..timeline.studio_selection import move_selection_command
        try:command=move_selection_command(self.project,selection,delta,page=self,locked_speakers=self.timeline.locked_speakers)
        except (ValueError,KeyError) as exc:
            self.save_state.setText(tr(str(exc)));return
        self.undo_stack.push(command)

    def _copy_selected_clip_group(self, selection, delta):
        if selection.cue_ids and not selection.video_ids and not selection.audio_ids:
            from ..timeline.caption_copy_command import capture_captions, PasteCaptionsCommand
            payload = getattr(selection, 'caption_payload', None) or capture_captions(
                self.project, selection.cue_ids, layer=getattr(selection, 'subtitle_layer', 'original'))
            if not payload['rows']:
                return
            start = min(row['cue']['start_ms'] for row in payload['rows'])
            try:
                command = PasteCaptionsCommand(self.project, payload, start + delta, changed=self._changed,
                                               speakers=getattr(selection, 'copy_speakers', None))
            except (ValueError, KeyError) as exc:
                self.save_state.setText(tr(str(exc)))
                return
            from .caption_clipboard import refused_by_a_lock
            if refused_by_a_lock(self, command):
                return
            self.timeline.set_subtitle_layer('original')
            outcome = command.outcome
            self.undo_stack.push(command)
            if not outcome['applied']:
                self.save_state.setText(outcome['error'] or '字幕复制未提交')
                return
            self.timeline._publish_clip_selection(command.copied_selection)
            return
        from ..timeline.studio_selection import copy_selection_command
        try:
            command = copy_selection_command(self.project, selection, delta, page=self,
                                             locked_speakers=self.timeline.locked_speakers)
        except (ValueError, KeyError) as exc:
            self.save_state.setText(tr(str(exc)))
            return
        self.undo_stack.push(command)
        self.timeline._publish_clip_selection(command.copied_selection)

    def _ripple_delete(self) -> None:
        from .studio_shortcut_actions import ripple_delete
        ripple_delete(self)

    def _delete_current(self) -> None:
        if self._editing_has_focus():return
        if self.timeline.puppet_rows is not None and self.timeline.puppet_rows.delete():return
        if self.timeline.active_subtitle_layer == "translation":
            from .studio_translation_edit import clear_translation
            clear_translation(self)
            return
        from .studio_transition_ui import delete_selected
        if delete_selected(self):return
        if self.timeline._unified_selection and self.timeline.clip_selection().count:
            from ..timeline.studio_selection import delete_selection_command
            try:
                from .native_intent import delete
                if delete(self,self.timeline.clip_selection()):
                    return
                command=delete_selection_command(self.project,self.timeline.clip_selection(),page=self,locked_speakers=self.timeline.locked_speakers)
            except (ValueError,KeyError) as exc:
                self.save_state.setText(tr(str(exc)));return
            self.undo_stack.push(command)
            from ..timeline.studio_selection import ClipSelection
            self.timeline._publish_clip_selection(ClipSelection())
            return
        from ..timeline.studio_track_delete import delete_current
        return delete_current(self)

    def _delete_selected_timeline_segments(self) -> None:
        project = self.project
        if project is None:
            return
        sequence = sequence_of(project)
        selected = [item.id for item in sequence.segments if item.id in self.timeline.selected_segment_ids]
        if sequence.video_track_locked or not selected:
            return
        with self._interaction_runtime_audit.measure("Delete"):
            from ..timeline.studio_track_delete import delete_clips
            from ..timeline.studio_media_pool import primary_video_track_id
            delete_clips(self, primary_video_track_id(project), selected)

    def _select_all_timeline_cues(self) -> None:
        if not self.project:
            return
        self._manual_selection_hold = True
        current_markers = self._selection_latency.snapshot()["markers_ms"]
        if not current_markers or "T1_shortcut_handler" in current_markers:
            self._selection_latency.begin()
        token = self._selection_latency.token
        self._selection_latency.mark("T1_shortcut_handler", token=token)
        from ..projects.document_read import read_records_only
        rows = read_records_only(self.project)
        active_id = self.selected_cue_id or (rows[0].id if rows else "")
        scope = SelectionScope.all(len(rows), active_id)
        self.cue_table.expect_selected_rows_paint(token)
        self.timeline.selected_segment_id = ""
        self.timeline.selected_segment_ids.clear()
        self.cue_controller.apply_selection_scope(scope)
        self._selection_settle_frame(token, 3)

    def _cue_table_selection_changed(self, *_args) -> None:
        self._selection_latency.increment("selectionChanged")
        self.cue_controller.table_selection_changed()

    def _cue_table_clicked(self, _index) -> None:
        self._manual_selection_hold = bool(self.selected_cue_id)
        if self._manual_selection_hold:
            self.timeline.selected_video_clip_id = ''
            self.timeline.selected_track_header = None

    def _cue_table_current_changed(self, *_args) -> None:
        self._selection_latency.increment("currentChanged")

    def _selection_first_visual(self, token: int) -> None:
        self._selection_latency.increment("table_paint")
        self._selection_latency.mark("T4_first_visible_selected_row_paint", token=token)

    def _selection_settle_frame(self, token: int, remaining: int) -> None:
        if token != self._selection_latency.token:
            return
        if remaining > 0:
            QTimer.singleShot(
                16,
                lambda: self._selection_settle_frame(token, remaining - 1),
            )
            return
        self._selection_latency.mark("T6_event_loop_settled", token=token)

    def selection_latency_snapshot(self) -> dict[str, object]:
        return self._selection_latency.snapshot()

    def save(self, *, on_finished=None):
        return self.project_controller.save(
            save_project_fn=save_project, message_box_fn=studio_message_box,
            on_finished=on_finished,
        )

    def _wait_for_autosave_worker(self, timeout: float = 2.0) -> None:
        worker = self._autosave_thread
        if worker and worker.is_alive():
            worker.join(timeout=max(0.0, float(timeout)))
        if worker and worker.is_alive():
            raise TimeoutError("自动保存仍在写入；正式保存未阻塞界面，可稍后重试。")

    def _autosave(self) -> None:
        if getattr(self, '_caption_split_session', None) is not None:
            self._autosave_timer.start(1000)
            return
        if self._studio_preferences().get('autosave_enabled', True) is False:
            return
        from ..projects.persistence_queue import queue_for
        if queue_for(self).busy:
            return
        if getattr(getattr(self, "_cue_timing_preview", None), "active", False):
            self._autosave_timer.start(100)
            return
        paint = getattr(self, 'paint_card', None)
        if paint is not None and paint.editor.busy:      # the pen is down: writing the project can wait for its lift
            self._autosave_timer.start(300)
            return
        if not self.project or (
            self.undo_stack.isClean() and not self._recovered_autosave_pending
        ):
            return
        now = time.monotonic()
        deadline = self._autosave_deadline
        delay = deadline.delay_seconds(now)
        # A selection or tool switch is input but isn't a document edit.
        # Let its first paint precede an idle save, never move the dirty
        # deadline or change the synchronous close / explicit save paths.
        if delay <= 0 and deadline.dirty_since is not None:
            quiet = perf_counter() - getattr(self, '_last_editor_input', 0.0)
            if quiet < .2:
                delay = min(.2 - quiet, deadline.dirty_since + deadline.interval_seconds - now)
        if delay > 0:
            self._autosave_timer.start(max(1, round(delay * 1000)))
            return
        # Use the exact view passed to capture, even if publication changes
        # a control synchronously. Do not re-read the entire Qt layout.
        captured = self._capture_studio_state()
        self._last_autosave_view = (id(self.project), copy.deepcopy(captured))
        if not self._autosave_worker_running:
            self._autosave_deadline.mark_started()
            bind_text(self.save_state, translate('正在自动保存…', current_language()))
            self.save_state.setToolTip("")
            self._start_autosave_worker(self._autosave_generation)

    def _start_autosave_worker(self, generation: int, *, draft_only: bool = False) -> None:
        if getattr(self, '_caption_split_session', None) is not None:
            self._autosave_timer.start(1000)
            return
        from ..projects.persistence_queue import SaveRequest, queue_for
        from ..projects.unified_background import BackgroundRevision, capture_recovery
        from ..projects.editor_recovery import detach_snapshot
        from ..diagnostics.save_trace import SaveTrace
        from ..playback.playback_gc_budget import gui_collection_window
        queue = queue_for(self)
        if self.project is None or queue.busy:
            return
        project = self.project
        session_generation = self.session.generation
        runtime = getattr(project, '_studio_state_runtime', None)
        if runtime is not None and runtime._active is not None:
            self._autosave_timer.start(25)
            return
        trace = SaveTrace()
        trace.start_gc()
        captured_at = time.monotonic()
        try:
            with trace.activate(), trace.span('gui.snapshot'), gui_collection_window('recovery_capture', max_seconds=1):
                revision = capture_recovery(self, project, generation)
            draft = detach_snapshot(self._draft_recovery.snapshot())
            writer = save_autosave if save_autosave is not _ORIGINAL_SAVE_AUTOSAVE else None
            request = SaveRequest('recovery', revision, self.project_path, trace,
                                  session_id=self._autosave_session_id, draft=draft, writer=writer)
        except Exception as exc:
            trace.stop_gc()
            self._autosave_failed(generation, str(exc))
            return

        def completed(outcome):
            if outcome.superseded:
                return
            if self.project is not project or self.session.generation != session_generation:
                return
            if outcome.error is not None:
                self._autosave_failed(generation, str(outcome.error))
                return
            if self._discard_own_autosave_if_saved(outcome.path):
                # Undone back to the saved version while this was written (2026-12-09).
                self._autosave_worker_running = False
                self._autosave_deadline.mark_succeeded()
                self._autosave_timer.stop()
                bind_text(self.save_state, '已保存')
                self.save_state.setToolTip("")
                return
            if isinstance(revision, BackgroundRevision) and (
                    generation != self._autosave_generation or not revision.stamp.current(project)):
                # The queue schedules the remaining edits on idle. Keeping the
                # expired deadline would freeze another revision every few edits.
                self._autosave_deadline.mark_older_checkpoint(captured_at)
                return
            self._draft_autosave_base = (outcome.request.revision, outcome.path)
            lease = self._draft_recovery.lease
            if draft is not None and lease is not None and lease['valid'] is draft['valid'] and draft['valid'].is_set():
                self._draft_recovery.saved_revision = draft['revision']
            self._autosave_profile.append(dict(generation=generation, save_id=trace.save_id,
                **(outcome.phases or {}), thread='studio-persistence'))
            del self._autosave_profile[:-128]
            self._autosave_ready(generation)
        queue.submit(request, completed)

    def _autosave_ready(self, generation: int) -> None:
        self._autosave_worker_running = False
        if generation != self._autosave_generation:
            # Re-enter through the event loop instead of recursively starting a
            # worker in the queued completion slot. One millisecond preserves
            # latest-wins without the former full autosave interval delay.
            self._autosave_timer.start(1)
            return
        self._autosave_deadline.mark_succeeded()
        self._last_autosave_at = datetime.now().strftime("%H:%M:%S")
        if getattr(getattr(self, '_persistence_queue', None), 'saving_formal', False):
            return
        conflict = getattr(self, '_save_conflict', None)
        if conflict is not None and conflict == (id(self.project), self.session.generation):
            # A recovery point does not resolve the conflict on the formal path.
            from ..projects.studio_save import show_save_conflict
            show_save_conflict(self)
            return
        failure = getattr(self, '_formal_save_error', None)
        if failure is not None and failure[:2] == (id(self.project), self.session.generation):
            bind_text(self.save_state, '恢复点已保存，正式保存仍需按 Ctrl+S 重试')
            self.save_state.setToolTip(failure[2])
            return
        bind_text(self.save_state, '自动恢复点已保存 · {time}（Ctrl+S 正式保存）', time=self._last_autosave_at)
        bind_text(self.save_state, '恢复快照已安全写入磁盘；正式工程仍保留未保存修改。', property='toolTip')
        check = getattr(self, "_evidence_idle_check", None)
        if check is not None:
            check.start()

    def _undo_returned_to_saved(self, clean: bool) -> None:
        """Undo or redo back to the saved version drops this session's recovery point.

        2026-12-09: it held the undone edit and was newer than the formal file, so closing
        asked nothing and reopening restored the undone edit without asking.
        """
        if clean and self.undo_stack.count():
            self._discard_own_autosave_if_saved()

    def _discard_own_autosave_if_saved(self, path: Path | str | None = None) -> bool:
        """With nothing unsaved, remove this session's recovery file; True when nothing is unsaved.

        Recovery files of other sessions (a crash, another window) are left alone.
        """
        from ..projects.project_dirty_guard import ProjectDirtyGuard
        if self.project is None or self.project_path is None or ProjectDirtyGuard(self).is_dirty():
            return False
        from ..projects.studio_project import discard_own_autosave, session_autosave_places
        try:
            if path is not None:
                targets = [Path(path)]
            else:
                # Asked at every undo that ends at the saved version. The names are fixed for a session, and
                # working them out follows links on a drive that can be a slow share. Deleting checks them again.
                named = self.project.project_id, str(self.project_path), self._autosave_session_id
                beside = (Path(named[1]).parent / 'autosave').is_dir()      # a project's own folder comes first
                kept = getattr(self, '_own_autosave', None)
                if kept is None or kept[0] != (named, beside):
                    kept = self._own_autosave = (named, beside), session_autosave_places(*named)
                targets = kept[1]
            for target in targets:
                if target.is_file() and discard_own_autosave(target):
                    self._studio_trace("AUTOSAVE_DISCARDED_AT_SAVED_VERSION", autosave_path=str(target))
        except Exception as exc:  # noqa: BLE001 - an undo must never fail over a recovery point
            self._studio_trace("AUTOSAVE_DISCARD_FAILED", error=f"{type(exc).__name__}: {exc}"[:200])
        return True

    def _autosave_failed(self, generation: int, message: str) -> None:
        self._autosave_worker_running = False
        if self.project and (generation == self._autosave_generation
                             or self._autosave_deadline.dirty_since is not None):
            # A newer edit can arrive while a write fails. Keep it dirty,
            # but do not let it restart the same failed writer immediately.
            retry = self._autosave_deadline.mark_failed(time.monotonic())
            bind_text(self.save_state, translate('自动保存失败', current_language()))
            bind_text(self.save_state, '自动保存失败: {message}', property='toolTip', message=message)
            self._autosave_timer.start(max(1, round(retry * 1000)))

    def flush_autosave(self) -> Path | None:
        """Synchronously preserve the latest dirty state during normal shutdown."""
        if getattr(self, '_caption_split_session', None) is not None:
            self._autosave_timer.start(1000)
            return None
        if not self.project or (self.undo_stack.isClean() and not self._recovered_autosave_pending):
            return None
        self._capture_studio_state()
        if self._revision_store is None:
            self._revision_store = StudioRevisionStore(self.project)
        if save_autosave is _ORIGINAL_SAVE_AUTOSAVE:
            from ..projects.unified_document import attached
            if attached(self.project) is not None:
                from ..projects.unified_background import BackgroundRevision, capture_recovery
                from ..projects.unified_storage import save_shutdown_recovery
                from ..projects.unified_document import check_destination
                from ..system import studio_mode
                if not studio_mode.daily():            # there a recovery point is written beside the project
                    check_destination(self.project_path)
                snapshot = capture_recovery(self, self.project, self._autosave_generation + 1)
                write = save_shutdown_recovery
                if not isinstance(snapshot, BackgroundRevision):
                    write = lambda state, path, session_id: save_autosave_revision(state, path, session_id=session_id)
                with self._autosave_write_lock:
                    return write(snapshot, self.project_path, self._autosave_session_id)[0]
        revision = self._revision_store.refresh_persistence(self._autosave_generation + 1)
        from ..projects.unified_document import pin,check_destination
        check_destination(self.project_path)
        revision=pin(self.project,revision)
        with self._autosave_write_lock:
            if save_autosave is not _ORIGINAL_SAVE_AUTOSAVE:
                return save_autosave(revision, self.project_path)
            target, _phases = save_autosave_revision(revision, self.project_path, session_id=self._autosave_session_id)
            return target

    def _capture_studio_state(self) -> dict | None:
        if self.project is not None:
            from ..projects.save_ownership import access
            with access(self.project):
                return self._capture_studio_view_fields()

    def _capture_studio_view_fields(self) -> dict:
        from ..projects.save_ownership import capture_view_fields
        values = self._live_view_fields()
        capture_view_fields(self.project, values)
        return values

    def _live_view_fields(self) -> dict:
        duration = timeline_duration_ms(self.project) or max(
            (cue.end_ms for cue in self.project.cues), default=1
        )
        visible = max(1, self.timeline.visible_duration_ms)
        return {
            "last_selected_cue": self.selected_cue_id,
            "playhead_ms": self.timeline.playhead_ms,
            "zoom": max(.01, duration / visible),
            "timeline_view": {"mode": self.timeline._view_mode, "duration_ms": visible},
            "scroll_ms": self.timeline.visible_start_ms,
            "bilingual_mode": self.bilingual_button.isChecked(),
            "follow_playhead": self.follow_playhead_toggle.isChecked(),
            "timeline_snap_enabled": bool(self.timeline.snap_enabled),
            "timeline_tool": self.timeline.tool_mode,
            # 2026-09-18 VIII：三类轨高独立持久化（右侧 rail / 分界线拖动共享）。
            "timeline_track_heights": self.timeline.track_heights(),
            "layout": self._project_layout_fields(),
        }

    def _project_layout_fields(self):
        from .studio_context_tabs import context_tab_state
        view = self.panel_layout.view
        normal = view.normal
        if normal is not None:
            return dict(normal['fields'], **context_tab_state(self._last_context_tab),
                        editor_fields=dict(self._editor_field_visibility))
        rows = (self.timeline.puppet_rows.divided() if self.timeline.puppet_rows is not None
                else self.workspace_splitter.sizes())
        if view.preview.outside and self.upper_splitter.isHidden():
            below = round(sum(rows) * self.panel_layout.layout.timeline)
            rows = [sum(rows) - below, below]
        return {
            "upper_sizes": self.panel_layout.project_sizes(),
            "workspace_sizes": rows,
            "center_sizes": (list(view.preview.docked_sizes) if view.preview.outside else self.center_splitter.sizes()),
            "context_collapsed": not self.context_panel.isVisible(),
            # Older versions read the number. Current versions read the stable tab id.
            **context_tab_state(self._last_context_tab),
            "cue_list_visible": self.source_tabs.isVisible(),
            "editor_visible": self.cue_editor.isVisible(),
            "context_visible": self.context_panel.isVisible(),
            "editor_fields": dict(self._editor_field_visibility),
        }

    def _toggle_drawer(self, index: int) -> None:
        # Keyboard and queued tab changes also need the existing input
        # grace period before the deferred project-load heap sweep.
        from ..playback.playback_gc_budget import note_gui_interaction
        note_gui_interaction()
        self._last_context_tab = max(0, min(self.context_drawer.count() - 1, int(index)))
        self._tool_page_picked(self._last_context_tab)
        self.context_drawer.setCurrentIndex(self._last_context_tab)
        self._show_context_panel()

    def _tool_page_picked(self, index: int) -> None:
        """The tool page the user asked for: choosing a clip no longer replaces it (2026-12-23)."""
        self._picked_tool_page = int(index)

    def _remember_context_tab(self, index: int) -> None:
        if index >= 0:
            self._last_context_tab = int(index)
            # Shortcuts and queued switches don't pass the mouse input filter.
            self._last_editor_input = perf_counter()

    def _show_context_panel(self) -> None:
        """Open the tool panel now for callers that use it immediately."""
        from ..design.transitions import stop_panel_motion
        stop_panel_motion(self.context_panel)
        self._show_context_panel_now()

    def _show_context_panel_now(self, reveal: bool = False) -> None:
        self.panel_layout.reveal_tools()
        self.context_drawer.setCurrentIndex(self._last_context_tab)
        self.context_expand_button.setChecked(True)
        action = getattr(self, "workspace_actions", {}).get("context")
        if action is not None:
            action.blockSignals(True)
            action.setChecked(True)
            action.blockSignals(False)
        sizes = self.upper_splitter.sizes()
        if len(sizes) == 3 and sizes[2] < 370 and self.upper_splitter.widget(2) is self.context_panel:
            total = max(1110, sum(sizes))
            left = max(380, sizes[0])
            context = min(430, max(380, round(total * 0.22)))
            self.upper_splitter.setSizes([left, max(420, total - left - context), context])

    def _collapse_context_panel(self, animate: bool = True) -> None:
        self.panel_layout.before_fold()
        self._last_context_tab = self.context_drawer.currentIndex()
        self.context_panel.hide()
        self.context_expand_button.setChecked(False)
        action = getattr(self, "workspace_actions", {}).get("context")
        if action is not None:
            action.blockSignals(True)
            action.setChecked(False)
            action.blockSignals(False)

    def _toggle_context_panel(self, checked: bool | None = None) -> None:
        show = bool(checked) if checked is not None else not self.context_panel.isVisible()
        self._show_context_panel() if show else self._collapse_context_panel()

    @property
    def highlight_panel(self):
        # Explicit commands may target the tool while its tab is hidden.
        panel = self.__dict__.get("_highlight_surface")
        if panel is None:
            raise AttributeError("highlight_panel")
        panel.ensure_controls()
        return panel

    def _open_clip_assistant(self) -> None:
        if self.project is None or getattr(self, "_project_view_state", "") == "hub":
            self.project_controller.create_blank_project(focus_clip_assistant=False)
            if self.project is None or getattr(self, "_project_view_state", "") == "hub":
                return
        self._show_context_panel()
        if hasattr(self, "context_drawer"):
            self.context_drawer.setCurrentIndex(
                int(getattr(self, "highlight_tab_index", max(0, self.context_drawer.count() - 2)))
            )
        if hasattr(self, "highlight_panel") and self.project is not None:
            sequence = sequence_of(self.project)
            self.highlight_panel.set_project_status(self.project, sequence.danmaku_path)

    def _create_blank_studio(self) -> None:
        self.project_controller.create_blank_project(focus_clip_assistant=False)

    def _sync_video_empty_state(self) -> None:
        hint = getattr(self, "video_empty_hint", None)
        if hint is None:
            return
        path = str(self.project.media.path or "").strip() if self.project else ""
        timeline_empty = False
        if self.project is not None:
            sequence = sequence_of(self.project)
            timeline_empty = bool(sequence.empty_timeline and not sequence.segments)
        # A migrated audio project can retain a disabled V1 clip. Determine
        # audio-only mode from playable video clips, rather than from whether
        # the legacy lane object still exists, so the center surface does not
        # present a misleading black video viewport.
        has_playable_video = bool(
            self.project is not None
            and any(
                track.enabled and any(clip.enabled for clip in track.clips)
                for track in self.project.video_tracks
            )
        )
        audio_only = bool(
            self.project is not None
            and path
            and not has_playable_video
            and any(track.clips for track in self.project.audio_tracks)
        )
        hiding_ingest = (
            self._media_ingest_state in {"LOADING", "ERROR"}
            and str(getattr(self, "_pending_media_mode", "primary") or "primary") == "primary"
        )
        empty = self.project is not None and (
            not path or hiding_ingest or timeline_empty or audio_only
        )
        if timeline_empty:
            bind_text(self.video_empty_label, '时间线为空')
            bind_text(self.video_empty_note, '已清除旧画面、字幕和播放状态；按 {key} 可恢复',
                      key=self._shortcut_key_text("undo"))
            self.video_empty_import.hide()
        elif audio_only:
            bind_text(self.video_empty_label, '纯音频工程')
            bind_text(self.video_empty_note, '{value0} · 音频波形与字幕预览 · 当前时间随 ProjectClock 更新', value0=Path(path).name)
            self.video_empty_import.hide()
        elif self._media_ingest_state == "EMPTY":
            bind_text(self.video_empty_label, '拖入视频或音频')
            bind_text(self.video_empty_note, '支持 MP4 / FLV / MKV / MOV / MP3 / WAV 等常用格式')
            self.video_empty_import.show()
        # LOADING and ERROR own their explanatory/recovery copy through
        # _set_media_ingest_state(); READY is hidden below.  Do not replace
        # those states with the generic empty-project prompt.
        hint.setVisible(empty)
        video = getattr(self, "video", None)
        if video is not None:
            video.setVisible(not empty)
        if empty:
            hint.raise_()

    def _set_major_panel_visible(self, panel: str, visible: bool, animate: bool = False) -> None:
        """Show or hide a major panel now; ``animate`` (the user's own toggles) slides it."""
        visible = bool(visible)
        if panel == "cue_list":
            from ..design.transitions import stop_panel_motion, transfer_panel_visibility
            if visible:
                self.panel_layout.view.restore()
            else:
                self.panel_layout.before_fold()
            side = self.panel_layout.slide_side('list')        # None beside the tracks or as a tab: it just appears
            if animate and side:
                transfer_panel_visibility(self.source_tabs, side, visible,
                                          lambda: self.source_tabs.setVisible(visible))
            else:
                stop_panel_motion(self.source_tabs)
                self.source_tabs.setVisible(visible)
        elif panel == "context":
            if visible:
                self._show_context_panel()
            else:
                self._collapse_context_panel(animate)
        action = self.workspace_actions.get(panel)
        if action is not None and action.isChecked() != visible:
            action.blockSignals(True)
            action.setChecked(visible)
            action.blockSignals(False)
        if panel == "cue_list" and hasattr(self, "cue_list_toggle_button"):
            self.cue_list_toggle_button.blockSignals(True)
            self.cue_list_toggle_button.setChecked(visible)
            self.cue_list_toggle_button.blockSignals(False)

    def _set_editor_field_visible(self, field: str, visible: bool) -> None:
        if field not in self._editor_field_visibility:
            return
        self._editor_field_visibility[field] = bool(visible)
        for widget in self.editor_field_widgets.get(field, ()):
            widget.setVisible(bool(visible))
        self._editor_compact_visibility = None
        self._update_editor_compactness()
        action = self.editor_field_actions.get(field)
        if action is not None and action.isChecked() != bool(visible):
            action.blockSignals(True)
            action.setChecked(bool(visible))
            action.blockSignals(False)

    def _apply_default_timeline_height(self) -> None:
        if not self.project:
            return
        # Rows actually shown (the collapsed secondary group is one row).
        subtitle_tracks = len(self.timeline._display_rows())
        from ..projects.document_read import read_value
        translations = read_value(self.project,'generation_metadata','translations',{})
        if self.timeline.bilingual and isinstance(translations, dict) and translations:
            subtitle_tracks += 1
        if subtitle_tracks <= 2:
            target = 320
        elif subtitle_tracks <= 5:
            target = 380
        else:
            target = 430
        sizes = self.workspace_splitter.sizes()
        total = sum(sizes) or max(500, self.workspace_splitter.height())
        # Show every row when that takes at most ~42% of the workspace (the
        # widget minimum no longer grows with the speaker count).
        # 2026-11-09: the splitter sizes the whole timeline host, so the
        # toolbar, range bar and overview strip above the timeline count too
        # (without them the last subtitle row ended under the pinned V1).
        host = self.timeline.parentWidget()
        chrome = (host.height() - self.timeline.height()) if host is not None and host.height() > self.timeline.height() else 0
        chrome = max(chrome, getattr(getattr(self, 'timeline_overview', None), 'HEIGHT', 0) + 44)
        target = max(target, min(self.timeline.preferred_height() + chrome, round(total * 0.45)))
        # 2026-10-22: on short windows (1080p at 125%) the video keeps the
        # larger half; the rows scroll and the divider is free to move.
        target = min(target, max(210, total - 240), max(210, round(total * 0.45)))
        self.workspace_splitter.setSizes([max(240, total - target), target])

    def _apply_default_workspace_layout(self, *, upper: bool = True, timeline: bool = True) -> None:
        """Give common 16:9 media the largest practical central viewport."""
        if not self.project:
            return
        width = max(1, int(self.project.media.width or 1920))
        height = max(1, int(self.project.media.height or 1080))
        if upper and width / height >= 1.55:
            total = max(900, self.upper_splitter.width())
            context = min(480, max(420, round(total * 0.24)))
            left = min(420, max(self.source_tabs.minimumWidth(), round(total * 0.22)))
            center = max(360, total - left - context)
            if left + center + context > total:
                left = max(self.source_tabs.minimumWidth(), total - center - context)
            self.upper_splitter.setSizes([left, max(360, total - left - context), context])
        if timeline:
            self._apply_default_timeline_height()

    def _toggle_cue_list(self) -> None:
        self._set_major_panel_visible("cue_list", not self.source_tabs.isVisible(), animate=True)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key_Control, Qt.Key_Shift, Qt.Key_Alt, Qt.Key_Meta):
            return super().keyPressEvent(event)
        from .caption_clipboard import handle_key as caption_key
        if caption_key(self, event):
            event.accept()
            return
        from .studio_translation_edit import handle_key
        if handle_key(self, event):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and not self._editing_has_focus() and self.timeline.cancel_selection_gesture():
            event.accept()
            return
        if self._review_mode and event.key() == Qt.Key.Key_Escape:
            self._exit_review()
            event.accept()
            return
        if not self._editing_has_focus():
            sequence = QKeySequence(event.keyCombination()).toString(
                QKeySequence.SequenceFormat.PortableText
            )
            if self._dispatch_shortcut_key(sequence, auto_repeat=event.isAutoRepeat(), timestamp=event.timestamp()):
                event.accept()
                return
        super().keyPressEvent(event)

    def retranslate_ui(self):
        from ..projects.project_display_name import display_project_name
        if self.project is None:
            bind_text(self.filename, tr('2ByteASR  兔白字幕'))
            self._refresh_studio_empty_state(rescan=False)
        else:
            user_text(self.filename).setText(display_project_name(path=self.project_path, project=self.project))
        self._context_tab_mode = ""
        self._editor_compact_mode = None
        self._update_context_tab_labels()
        self._update_editor_compactness()
        self._sync_navigation_chrome()
        self._refresh_cue_list_summary()
        from ..caption_style.studio_style_controller import _refresh_appearance_summaries
        _refresh_appearance_summaries(self)
        summary = getattr(self, 'style_scope_summary', None)
        if self.project is not None and summary is not None:
            from .presentation_scope import capture_scope, describe_scope
            summary.setText(describe_scope(self, capture_scope(self)))
        self.cue_model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, 4)
        self.cue_table.viewport().update()
        self.timeline.update()

    def _refresh_cue_list_summary(self) -> None:
        self._refresh_bulk_review_button()
        # 2026-09-19 P0：统计芯片口径=当前活动序列的投影视图（与列表/
        # 时间轴一致）；QC 查找按源 id 解析。
        if self.project:
            from ..timeline.studio_edit_sequence import projected_cues
            from .studio_cue_table import _source_key

            view_cues = projected_cues(self.project, domain="timeline")
        else:
            view_cues = []
        total = len(view_cues)
        # 2026-10-18 (user): 跳转 numbers the captions as listed here and
        # follows the selection (see _sync_jump_position).
        store=getattr(self,'_revision_store',None)
        root=root_of(self.project) if view_cues is read_cues(self.project) else None
        names=root.identities() if root is not None else None      # one object until a caption comes or goes
        if names is not None:self._cue_jump_order=view_cues        # a live view: current times, no copies
        jump_key=names if names is not None else ((id(self.project),id(read_cues(self.project)),len(read_cues(self.project)),store.mapping_revision)
                  if self.project is not None and self.project.render_settings.get('_cue_domain')=='timeline'
                  and store is not None and store.project is self.project else None)
        known=getattr(self,'_cue_jump_cache_key',None)
        if names is not None:
            if known is not names:
                from ..timeline.studio_edit_sequence import source_cue_id_of
                self._cue_jump_index={key:i for i,(key,_) in enumerate(names)}
                if root._derived():
                    for i,(key,_) in enumerate(names):self._cue_jump_index.setdefault(source_cue_id_of(key),i)
                self._cue_jump_cache_key=names
        elif jump_key is None or jump_key != known:
            self._cue_jump_order = list(view_cues)
            self._cue_jump_index = {}
            for index, cue in enumerate(view_cues):
                self._cue_jump_index.setdefault(str(cue.id), index)
                self._cue_jump_index.setdefault(_source_key(cue), index)
            self._cue_jump_cache_key=jump_key
        # Translation tools above retain their project-wide lookup. The
        # footer follows the same visible rows as the previous/next buttons.
        visible_total = self.cue_model.rowCount()
        self.jump_spin.blockSignals(True)  # a clamped value is not the user's number
        self.jump_spin.setRange(1, max(1, visible_total))
        self.jump_spin.blockSignals(False)
        self.cue_total_label.setText(f"/ {visible_total}")
        self._sync_jump_position()
        if not self.project:
            for key, label in {'all': '全部', 'priority': '建议确认', 'critical': '需要检查'}.items():
                if key in self.cue_filter_buttons:
                    bind_text(self.cue_filter_buttons[key], '{label} {count}', label=tr(label), count='0' if key == 'all' else '--')
            return
        scope = set(self.cue_model.scope_ids) if self.cue_model.scope_ids is not None else None
        counted_cues = view_cues
        filtered = getattr(self.cue_model, '_filtered_root', None)
        if (root is not None and filtered is not None and filtered.root is root
                and self.cue_model.filter_status == "all" and not self.cue_model.review_anchor_id
                and hasattr(filtered.tree, "page_records")):
            # Reuse the query bitmap. Only sparse issue/risk IDs need membership checks.
            counted_cues = filtered.tree
        elif scope is not None or self.cue_model.query.strip():
            counted_cues = [cue for cue in view_cues if (scope is None or cue.id in scope)
                            and self.cue_model.matches_query(cue)]
        if hasattr(counted_cues, "page_records") and counted_cues is not view_cues:
            counted_ids = self.cue_model._cue_row_lookup
        else:
            counted_ids = ({key for key,_ in names} if names is not None and counted_cues is view_cues else
                           {cue.id for cue in counted_cues})
        counts = {"all": len(counted_cues), "priority": 0, "critical": 0, "pending": 0, "issue": 0, "done": 0}
        # One risk table and QC result for the whole pass (per-cue lookups
        # rebuilt the table each time: O(n^2), ~0.5 s per edit at 3000 cues).
        from ..subtitle_rules.studio_review import cached_review_risks
        risks = cached_review_risks(self.project, refresh=False)
        if {"pending", "issue", "done"}.intersection(self.cue_filter_buttons):
            for cue in counted_cues:
                counts[_cue_status(self.project, cue, risks)] += 1
        if self.project.render_settings.get('_cue_domain') == 'timeline':
            # Independent cues have unique persistent IDs. The published
            # risk table is sparse. Most long projects have far fewer risks
            # than captions and the normal toolbar only displays risk counts.
            levels = (row.get("level") for key, row in risks.items()
                      if key in counted_ids and isinstance(row, dict))
        else:
            # A source cue can have several visible projections. Count each.
            levels = (_cue_review_level(self.project, cue, risks) for cue in counted_cues)
        for level in levels:
            if level == "suggested":
                counts["priority"] += 1
            elif level == "high":
                counts["critical"] += 1
        captions = {"all": "全部", "priority": "建议确认", "critical": "需要检查", "pending": "未审核", "issue": "有问题", "done": "已处理"}
        from ..subtitle_rules.current_issues import published_issue_view
        issue_view=published_issue_view(self.project)
        current_rows=[r for r in issue_view.records if r.disposition=='actionable'
                      and any(k in counted_ids for k in r.cue_ids or (r.cue_id,))]
        review_ids = {key for row in current_rows for key in row.cue_ids or (row.cue_id,) if key in counted_ids}
        issue_summary=tr('{count} 条字幕，包含 {issues} 个问题点',count=len(review_ids),issues=len(current_rows))
        unmapped = issue_view.statistics().get('segmentation_fallback', {}).get('unmapped', 0)
        if unmapped:
            issue_summary += tr('，另有 {count} 个历史断句范围待定位',count=unmapped)
        self._current_issue_summary=issue_summary
        for key, button in self.cue_filter_buttons.items():
            if key in {'priority', 'critical'}:
                button.setToolTip(issue_summary+tr('。建议确认与需要检查按字幕互斥统计；无字幕的待试听区间、工程说话人问题另计。'))
            if key in {"priority", "critical"} and not hasattr(self.project, "_qc_result"):
                button.setText(f"{tr(captions[key])} --")
            else:
                button.setText(f"{tr(captions[key])} {counts[key]}")
        zero_cues = total == 0
        empty_priority = (
            not zero_cues
            and self.cue_model.filter_status in {"priority", "critical"}
            and self.cue_model.rowCount() == 0
        )
        list_shown = not zero_cues and not empty_priority
        self.cue_table.setVisible(list_shown)
        # 2026-12-04 (user: the empty card sat low): Qt gives a stretched nested layout its
        # share even when every widget in it is hidden, so the row kept half of the panel.
        row = getattr(self, 'cue_table_row', None)
        if row is not None and row.parentWidget() is not None:
            row.parentWidget().layout().setStretchFactor(row, 1 if list_shown else 0)
        self.cue_zero_state.setVisible(zero_cues)
        self.cue_empty_state.setVisible(empty_priority)
        # 四十三轮：识别运行时零态卡跟随可见性（流式字幕进来后零态隐藏）。
        sync_zero = getattr(self, "_sync_recognition_zero_state", None)
        if callable(sync_zero):
            sync_zero()
        from .studio_bilingual import sync_cue_list_layer_controls
        sync_cue_list_layer_controls(self)

    def _show_cue_more_menu(self) -> None:
        self.cue_list_more_button.click()

    def _fill_cue_list_menu(self, menu) -> None:
        menu.clear()
        from .translation_actions import add_actions
        add_actions(self, menu)
        cue_settings = menu.addAction(_icon("fa5s.sliders-h"), "显示当前 Cue 设置")
        cue_settings.triggered.connect(self._show_current_cue_settings)
        menu.addSeparator()
        menu.addAction(_icon("fa5s.cut"), "拆分", self._split_current)
        menu.addAction(_icon("fa5s.link"), "与下一条合并", self._merge_next)
        menu.addSeparator()
        for caption, delta in (("提前 100 ms", -100), ("提前 50 ms", -50), ("延后 50 ms", 50), ("延后 100 ms", 100)):
            menu.addAction(tr(caption), lambda amount=delta: self._nudge(amount))
        menu.addSeparator()
        menu.addAction(_icon("fa5s.trash-alt"), "删除", self._delete_current)
        menu.addSeparator()
        menu.addAction(_icon("fa5s.info-circle"), "媒体信息", self._show_media_info)

    def _show_current_cue_settings(self) -> None:
        self._expand_current_cue_editor()
        self.editor_metadata.show()
        for field in ("speaker", "start", "duration"):
            self._set_editor_field_visible(field, True)
        self._editor_compact_visibility = None
        self._update_editor_compactness()

    def _expand_current_cue_editor(self) -> None:
        button = getattr(self, "current_cue_section_button", None)
        if button is not None:
            button.setChecked(True)

    def _show_media_info(self) -> None:
        if not self.project:
            return
        media = self.project.media
        path = Path(media.path)
        details = [
            f"文件：{path.name}",
            f"路径：{path}",
            f"时长：{_format_ms(media.duration_ms)}",
        ]
        if media.fingerprint:
            details.append(f"媒体指纹：{media.fingerprint}")
        studio_message_box(self, QMessageBox.Icon.Information, tr('媒体信息'), "\n".join(details))

    def _show_timeline_menu(self, cue_id: str, global_pos: QPoint, layer: str = "original") -> None:
        self.timeline.set_subtitle_layer(layer)
        if layer == "translation":
            if cue_id not in self.timeline.translation_selected_ids:
                self.timeline.select_translation(cue_id)
            from .studio_translation_edit import build_menu
            menu = create_studio_menu(self)
            build_menu(self, menu, cue_id)
            menu.exec(global_pos)
            return
        if cue_id and cue_id not in self.selected_cue_ids():
            self.select_cue(cue_id)
        menu = create_studio_menu(self)
        if cue_id:
            # 2026-11-16: ask 兔白 about this line (her chat opens with it in the question).
            from ..app.bunny_chat import ask_about_cue
            menu.addAction(_icon("fa5s.comment-dots"), tr("问兔白这条"), lambda: ask_about_cue(self.window(), cue_id))
            from .studio_translation_edit import edit_translation
            menu.addAction(tr("添加／编辑译文"), lambda: edit_translation(self, cue_id))
            from .adaptive_menu import add_memory_menu
            add_memory_menu(self, menu, cue_id)
            from .listen_check_ui import add_recognition_fix_menu
            add_recognition_fix_menu(self, menu, cue_id)
            menu.addSeparator()
            from .clip_attributes_ui import add_caption_menu
            add_caption_menu(self, menu)                  # 复制 / 粘贴属性 (2026-12-16)
        from .translation_actions import add_actions
        add_actions(self, menu)
        menu.addAction(_icon("fa5s.cut"), "拆分当前字幕", self._split_current)
        if cue_id:
            # 2026-10-22: opens the text with a hint; Ctrl+Enter splits at the cursor (text_split).
            menu.addAction(_icon("fa5s.i-cursor"), tr("按文字位置拆分…"), lambda: self._open_text_split(cue_id))
        menu.addAction(_icon("fa5s.link"), "与下一条合并", self._merge_next)
        menu.addAction(_icon("fa5s.trash-alt"), "删除当前字幕", self._delete_current)
        if cue_id and getattr(self, "parent_card", None) is not None:
            self.parent_card.add_menu(menu)
        from ..projects.document_read import read_lookup
        current = read_lookup(self.project).get(self.selected_cue_id) if self.project and self.selected_cue_id else None
        if current is not None:
            # Role of this line's speaker (the only entry point while the
            # speaker sits in the collapsed secondary row).
            from .studio_speaker_roles import role_menu
            role_menu(self, menu, current.speaker_id)
        menu.addSeparator()
        menu.addAction(_icon("fa5s.magic"), "智能修轴", self._smart_align_current)
        if len(self.selected_cue_ids()) > 1:
            menu.addAction(_icon("fa5s.magic"), f"智能修轴选中字幕（{len(self.selected_cue_ids())}）", self._smart_align_selected)
        from ..subtitle_rules.language_rules import project_language
        from .studio_realign import aligner_language
        if self.project is not None and aligner_language(self.project):
            # Edited text: measure its word timing again on its own audio and grade
            # the cut positions (every aligner language since 2026-10-22; was Japanese).
            from .studio_realign import start_realign
            targets = self.selected_cue_ids() or ([self.selected_cue_id] if self.selected_cue_id else [])
            menu.addAction(_icon("fa5s.ruler-horizontal"), tr("重新对齐字词时间（{count} 条）", count=len(targets)),
                           lambda ids=list(targets): start_realign(self, ids))
            from ..media.vocal_enhancement import assets_present
            if targets and assets_present():
                menu.addAction(tr("增强人声后重新对齐字词"),
                               lambda ids=list(targets): start_realign(self, ids, enhance_voice=True))
        if self.project is not None and project_language(self.project) == "ja":
            from .studio_cut_refine import start_snap_cuts
            menu.addAction(_icon("fa5s.cut"), tr("按停顿校正日语切点（整个工程）"),
                           lambda: start_snap_cuts(self, None))
        loop_menu = menu.addMenu("当前字幕试听")
        for label, mode in (("整句", "full"), ("句首", "head"), ("句尾", "tail"), ("循环", "loop")):
            loop_menu.addAction(tr(label), lambda selected=mode: self._audition_selected_cue(selected))
        from .studio_audition_settings import show as show_audition_settings
        loop_menu.addSeparator()
        loop_menu.addAction(tr("试听设置…"), lambda: show_audition_settings(self))
        insert_menu = menu.addMenu(tr("插入字幕"))
        for label, mode in (("当前字幕之前", "before"), ("当前字幕之后", "after"), ("入点与出点之间", "range")):
            insert_menu.addAction(tr(label), lambda selected=mode: self.cue_controller.insert_relative(selected))
        from .studio_exact_timing import show as show_exact_timing
        menu.addAction(tr("精确字幕时间…"), lambda: show_exact_timing(self))
        from .studio_batch_timing import show as show_batch_timing
        menu.addAction(tr("批量调整字幕时间…"), lambda: show_batch_timing(self))
        selected_ids = self.selected_cue_ids()
        offset_menu = menu.addMenu("整体偏移")
        for delta in (-100, -50, 50, 100):
            offset_menu.addAction(f"{delta:+d} ms", lambda delta=delta, ids=selected_ids: self._apply_timing_offset(ids, delta))
        if self.project is not None:
            # 2026-10-09 (M16, user): the in/out row left the toolbar; the
            # range is named, reached and cleared here.
            from ..projects.project_range import effective_range, range_summary
            menu.addSeparator()
            summary, has_range = range_summary(self.project)
            title = menu.addAction(tr("入出点范围：{range}", range=summary) if has_range
                                   else tr("入出点范围：未设置（在播放头按 {mark_in} / {mark_out} 设置）",
                                           mark_in=self._shortcut_key_text("mark_in"),
                                           mark_out=self._shortcut_key_text("mark_out")))
            title.setEnabled(False)
            if has_range:
                menu.addAction(tr("跳到入点"), lambda: self._seek(effective_range(self.project)[0] / 1000.0))
                menu.addAction(tr("跳到出点"), lambda: self._seek(effective_range(self.project)[1] / 1000.0))
                menu.addAction(_icon("fa5s.times"), tr("清除入出点范围"), self._clear_range)
            else:
                menu.addAction(tr("在播放头设置入点（{key}）", key=self._shortcut_key_text("mark_in")), self._mark_in)
                menu.addAction(tr("在播放头设置出点（{key}）", key=self._shortcut_key_text("mark_out")), self._mark_out)
            # 2026-10-25: recognize only the in/out stretch again (studio_range_recognition).
            from .studio_range_recognition import add_range_action
            add_range_action(self, menu, _icon("fa5s.redo-alt"))
            from .caption_range_preparation import add_preparation_action
            add_preparation_action(self, menu)
        menu.exec(global_pos)

    def _apply_timing_offset(self, cue_ids: list[str], offset_ms: int) -> None:
        if len(cue_ids) > 1:
            from ..app.newbie_tasks import mark
            mark('shift_all')
        return self.cue_controller.apply_timing_offset(cue_ids, offset_ms)

    def _set_bilingual_mode(self, enabled: bool) -> None:
        """User toggle between original-only and bilingual display (undoable)."""
        from .studio_bilingual import apply_display
        if self.project:
            apply_display(self, mode="bilingual" if enabled else "original")
            return
        enabled = bool(enabled)
        self.mono_button.setChecked(not enabled)
        self.bilingual_button.setChecked(enabled)
        toggle = getattr(self, "bilingual_toggle_button", None)
        if toggle is not None:
            toggle.blockSignals(True)
            toggle.setChecked(enabled)
            toggle.blockSignals(False)
        self.translation_text.setVisible(enabled)
        self.timeline.set_bilingual(enabled)
        self.mono_display_action.blockSignals(True)
        self.bilingual_display_action.blockSignals(True)
        self.mono_display_action.setChecked(not enabled)
        self.bilingual_display_action.setChecked(enabled)
        self.mono_display_action.blockSignals(False)
        self.bilingual_display_action.blockSignals(False)
        if self.project:
            self.project.studio_state["bilingual_mode"] = enabled
            refresh_ass = getattr(self, "_refresh_ass_preview", None)
            if callable(refresh_ass):
                refresh_ass()


    def _ignore_ai_preview(self) -> None:
        self._retire_ai_variant_previews()
        drafts = getattr(self,'_theme_draft_coordinator',None)
        if drafts is not None: drafts.invalidate()
        self._pending_suggestion = None
        self._pending_web_theme = None
        storyboard = getattr(self, "ai_web_theme_storyboard_wrap", None)
        if storyboard is not None:
            storyboard.setVisible(False)
        stop_animation = getattr(self, "_stop_storyboard_animation", None)
        if callable(stop_animation):
            stop_animation()
        refine_row = getattr(self, "ai_refine_row", None)
        if refine_row is not None:
            refine_row.setVisible(False)
        self.ai_preview.clear()
        bind_text(self.ai_suggestion_title, '尚未生成当前视觉方案')
        bind_text(self.ai_confidence, '建议已忽略')
        if hasattr(self, "ai_suggestion_card"):
            self.ai_suggestion_card.hide()

    def _zoom_timeline(self, factor: float) -> None:
        if not self.project:
            return
        self.timeline.hold_manual_view()
        duration = timeline_duration_ms(self.project) or max((cue.end_ms for cue in self.project.cues), default=60_000)
        visible = min(max(1000, round(duration * 1.5)), max(1000, round(self.timeline.visible_duration_ms * factor)))
        center = self.timeline.visible_start_ms + self.timeline.visible_duration_ms // 2
        self.timeline.set_visible_window(center - visible // 2, visible)

    def _fit_timeline(self) -> None:
        if not self.project:
            return
        self.timeline.hold_manual_view()
        duration = timeline_duration_ms(self.project) or max((cue.end_ms for cue in self.project.cues), default=60_000)
        self.timeline.fit_all_time()

    def timeline_update(self) -> None:
        self.timeline.update()

    def _table_activated(self, index: QModelIndex) -> None:
        return self.cue_controller.table_activated(index)

    def _open_render_dialog(self, *, skip_preflight=False) -> None:
        entry_started = perf_counter()
        from ..projects.document_read import read_records_only
        self._studio_trace("EXPORT_ENTRY", entry="studio_video", export_type="video",
            schema_version=getattr(self.project, "schema_version", None),
            cue_count=len(read_records_only(self.project)),     # counting must not borrow the captions
            preview_ready=bool(self._preview_path),
            workspace_open=self.export_workspace is not None,
            loading=getattr(self, "_project_view_state", ""))
        if not self.project:
            self._studio_trace("EXPORT_ENTRY_BLOCKED", entry="studio_video", reason="no_project")
            studio_message_box(self, QMessageBox.Icon.Warning, tr('无法打开视频导出'), tr('请先打开工程。'))
            return
        # Export freezes its own ASS in StudioExportWorkspace._job. The
        # asynchronous, disposable preview is not an export prerequisite.
        style = getattr(self, 'style_controller', None)
        if style is not None and not style.flush_pending_application():
            return
        panel = getattr(self, 'caption_transform_panel', None)
        if panel is not None:
            panel.flush_commit()
        timing = getattr(self, '_cue_timing_preview', None)
        if timing is not None:
            timing.suspend_warm()
        if getattr(self, "_canvas_editor", None) is not None:
            self._commit_canvas_inline_edit()
        from ..exports.export_issues import export_issues, ExportPreflightError
        from ..exports.export_issues_ui import show_export_issues
        from ..projects.project_range import range_points
        from ..projects.unified_document import attached
        scope = {}
        try:
            start, end = range_points(self.project)
            scope = dict(start_ms=start, end_ms=end)
            # The Rust workspace checks the ticket before enabling any output.
            # Keep the synchronous entry check for legacy projects.
            issues = () if attached(self.project) is not None else export_issues(self.project, **scope)
        except Exception as exc:
            show_export_issues(self, error=exc, scope=scope,
                continue_callback=lambda: self._open_render_dialog(skip_preflight=True))
            return
        if not skip_preflight and any(issue.blocking for issue in issues):
            show_export_issues(self, error=ExportPreflightError(issues), scope=scope,
                continue_callback=lambda: self._open_render_dialog(skip_preflight=True))
            return
        self._cancel_scrub()
        if self.export_workspace is not None:
            self._close_export_workspace()
        bring_home(self)
        self._export_return_ui = dict(project=self.project, scope=self.selection_model.scope,
            style_scope=self.style_scope.currentData() if hasattr(self, 'style_scope') else None,
            viewport=(self.timeline.visible_start_ms, self.timeline.visible_duration_ms),
            vertical=self.timeline.vertical_scrollbar.value(),
            clips={name:copy.copy(getattr(self.timeline,name)) for name in (
                'selected_video_track_id','selected_video_clip_id','selected_video_clip_ids',
                'selected_segment_id','selected_segment_ids','selected_audio_track_id','selected_audio_clip_ids')
                if hasattr(self.timeline,name)})
        self.video.set_paused(True)
        self._export_interaction_before = self.video_compositor._interaction_enabled
        create_started = perf_counter()
        try:
            self.export_workspace = sys.modules[__name__].StudioExportWorkspace(
                self.project,
                str(self._preview_path or ""),
                project_path=self.project_path,
                parent=self,
                preview_widget=self.video,
            )
        except Exception as exc:
            import traceback
            self._studio_trace("EXPORT_ENTRY_FAILED", entry="studio_video", reason="workspace_setup",
                exception_type=type(exc).__name__, message=str(exc), traceback=traceback.format_exc())
            self.export_workspace = None
            self._restore_studio_video()
            self.video.show()
            self.video_compositor.set_interaction_enabled(self._export_interaction_before)
            self._export_return_ui = None
            self._sync_navigation_chrome()
            show_export_issues(self, error=exc, scope=scope,
                continue_callback=lambda: self._open_render_dialog(skip_preflight=True))
            return
        attach_started = perf_counter()
        self.export_workspace.back_requested.connect(self._close_export_workspace)
        self.export_workspace.render_succeeded.connect(lambda path: self._render_succeeded(path, False))
        self.project_controller.bind_export_saves(self.export_workspace)
        from ..design.ui_motion import settle_layout
        policy = self.video.sizePolicy()
        hidden_policy = self.video.sizePolicy()
        hidden_policy.setRetainSizeWhenHidden(True)
        updates_enabled = self.updatesEnabled()
        self.setUpdatesEnabled(False)
        try:
            self.video_compositor.set_interaction_enabled(False)
            self.position_overlay.hide()
            self.workspace_host.hide()
            self.workspace_splitter.hide()
            self.video.setSizePolicy(hidden_policy)
            self.export_workspace.attach_preview()
            show_started = perf_counter()
            self.layout().addWidget(self.export_workspace, 1)
            self.export_workspace.show()
            self.studio_render_button.setEnabled(False)
            self._sync_navigation_chrome()
            self.layout().activate()
            settle_layout(self.export_workspace)
            self.video.show()
        finally:
            self.video.setSizePolicy(policy)
            self.setUpdatesEnabled(updates_enabled)
        self._studio_trace("EXPORT_ENTRY_OPENED", entry="studio_video",
                           commit_ms=round((create_started-entry_started)*1000, 2),
                           workspace_ms=round((attach_started-create_started)*1000, 2),
                           preview_ms=round((show_started-attach_started)*1000, 2),
                           show_ms=round((perf_counter()-show_started)*1000, 2),
                           setup_ms=getattr(self.export_workspace, '_setup_ms', None))

    def _close_export_workspace(self) -> None:
        bring_home(self)                # also on the way home, to the library and to another project
        return_ui = getattr(self, '_export_return_ui', None)
        self._export_return_ui = None
        if self.export_workspace is not None:
            try:
                self.export_workspace.release_preview()
            except Exception:
                pass
            self._restore_studio_video()
            self.export_workspace.hide()
            self.export_workspace.deleteLater()
            self.export_workspace = None
            self.video_compositor.set_interaction_enabled(getattr(self, '_export_interaction_before', True))
            self.video_compositor.set_selected_clip(self.timeline.selected_video_clip_id)
        if hasattr(self, "workspace_splitter"):
            # 2026-11-10 (user: a black player rectangle stayed in the middle
            # of the screen after going back): Home calls this on every
            # return, also from the project library. workspace_layers keeps
            # the editor and the library mutually exclusive; showing the
            # editor while the library is the current layer put both up, and
            # the editor's native video window covered the library. Only the
            # current layer comes back.
            layers = getattr(self, "workspace_layers", None)
            if layers is None or layers.currentWidget() is self.workspace_splitter:
                self.workspace_splitter.show()
            self.workspace_host.show()
        if return_ui is not None and return_ui['project'] is self.project:
            if self.selection_model.scope != return_ui['scope']:
                self.cue_controller.apply_selection_scope(return_ui['scope'])
            if hasattr(self, 'style_scope') and return_ui['style_scope'] is not None:
                index = self.style_scope.findData(return_ui['style_scope'])
                if index >= 0:
                    self.style_scope.setCurrentIndex(index)
            for name, value in return_ui['clips'].items():
                setattr(self.timeline,name,value)
            self.timeline.set_visible_window(*return_ui['viewport'])
            self.timeline.vertical_scrollbar.setValue(return_ui['vertical'])
            self.video_compositor.set_selected_clip(self.timeline.selected_video_clip_id)
        if hasattr(self, "studio_render_button"):
            self.studio_render_button.setEnabled(True)
        self._cancel_scrub()
        self.unsetCursor()
        self._sync_navigation_chrome()

    def _cancel_scrub(self) -> None:
        """End any Studio numeric scrub before/after a modal child dialog."""
        for control in self.findChildren(QAbstractSpinBox):
            cancel = getattr(control, "_cancel_scrub", None)
            if callable(cancel):
                cancel()

    def _render_succeeded(self, path: str, preview: bool) -> None:
        if preview:
            self.video.load(path, "")

    @navigation_timed('studio.hide')
    def hideEvent(self, event) -> None:
        if getattr(self,'_close_requested',False):
            # Close has already revoked transport. The ensuing widget Hide
            # must not enqueue a pause against the stopped media epoch.
            super().hideEvent(event)
            return
        self._cancel_frame_step(all_pending=True)
        if self.window().isMinimized():
            # A minimized top-level window delivers child Hide events too.
            # It has not navigated away from Studio and still owns transport.
            self._window_minimized=True
            super().hideEvent(event)
            return
        if self.project is not None:
            self._navigation_view_token = getattr(self, '_navigation_view_token', 0)+1
            self._navigation_timeline_view = (self.project, self.session.generation,
                self.timeline.visible_start_ms, self.timeline.visible_duration_ms, self.timeline._view_mode)
            self.timeline._preserve_zoom_on_resize = True
        if getattr(self, '_caption_following', False):
            self.subtitle_edit_dock.hide()
        self._presentation_hidden = True
        self._gui_thread_handoff.release()
        timing = getattr(self, '_cue_timing_preview', None)
        if timing is not None:
            timing.suspend_warm()
        self._playback_gc_budget.close()
        publish = getattr(self, '_advanced_preview_publish_timer', None)
        if publish is not None and publish.isActive():
            self._navigation_publish_running = True
            publish.stop()
        hide_started = perf_counter()

        def hide_checkpoint(step: str) -> None:
            self._studio_trace(
                "HIDE_STEP",
                step=str(step),
                elapsed_ms=round((perf_counter() - hide_started) * 1000.0, 3),
            )

        hide_checkpoint("begin")
        overlay = getattr(self, "advanced_cue_overlay", None)
        if overlay is not None:
            self._advanced_overlay_restore = bool(overlay.isVisible())
            overlay.hide()
            self._advanced_visual_owner_cue_id = ""
        hide_checkpoint("advanced_overlay_hidden")
        if hasattr(self, "_visual_ownership"):
            self._visual_ownership.commit(VisualOwner.NONE)
        hide_checkpoint("ownership_revoked")
        video = getattr(self, "video", None)
        if video is not None:
            video.set_native_subtitle_visible(False)
            video.set_navigation_visible(False)
        hide_checkpoint("native_subtitle_hidden")
        position_overlay = getattr(self, "position_overlay", None)
        if position_overlay is not None:
            position_overlay.hide()
        hide_checkpoint("position_overlay_hidden")
        super().hideEvent(event)
        hide_checkpoint("complete")

    def _ensure_renderer_when_visible(self, *, reason: str, attempt: int = 0) -> None:
        """Restore only an active editor; queued work is fenced by the canvas.

        A hidden page or the Library never owns subtitle presentation. Each
        new visible interval schedules its own restoration callback.
        """

        if self._close_requested:
            return
        if not self.isVisible() or getattr(self, '_project_view_state', '') != 'open':
            return
        self.ensure_active_subtitle_renderer(reason=reason)

    @navigation_timed('studio.show')
    def showEvent(self, event) -> None:
        if getattr(self, '_window_minimized', False):
            self._window_minimized=False
            super().showEvent(event)
            self._queue_foreground_transport_restore()
            return
        self._presentation_hidden = False
        self._gui_thread_handoff.acquire()
        super().showEvent(event)
        self._queue_foreground_transport_restore()
        saved_view = getattr(self, '_navigation_timeline_view', None)
        if saved_view is not None:
            token = self._navigation_view_token
            def restore_view():
                if token != self._navigation_view_token:
                    return
                self.timeline._preserve_zoom_on_resize = False
                self._navigation_timeline_view = None
                project, generation, start, duration, mode = saved_view
                if (self._close_requested or not self.isVisible() or self.project is not project
                        or self.session.generation != generation):
                    return
                self.timeline.set_visible_window(start,duration)
                self.timeline._view_mode = mode
            QTimer.singleShot(0,restore_view)
        if getattr(self, '_caption_following', False):
            self._set_subtitle_editor_visible(True)
        pending, self._hidden_state_delta = getattr(self, '_hidden_state_delta', None), None
        if pending is not None and getattr(self, '_hidden_state_identity', None) == (id(self.project), self.session.generation):
            self._consume_state_delta(pending, _from_hidden=True)
        timing = getattr(self, '_cue_timing_preview', None)
        if timing is not None:
            timing.request_warm()
        video = getattr(self, 'video', None)
        if video is not None:
            video.set_navigation_visible(getattr(self, '_project_view_state', '') == 'open')
        if getattr(self, '_navigation_publish_running', False):
            self._navigation_publish_running = False
            self._advanced_preview_publish_timer.start()
        _queue_ai_provider_refresh(self)
        # Initial project selection often happens before this page is shown;
        # always recompute visibility instead of relying on a prior-visible flag.
        restore = bool(getattr(self, "_advanced_overlay_restore", False))
        self._advanced_overlay_restore = False
        if restore:
            self.video._defer_media_callback(0, self._sync_advanced_cue_overlay, source="show_advanced")
        self.video._defer_media_callback(
            0, lambda: self._ensure_renderer_when_visible(reason="show_event"), source="show_renderer",
        )
        self.video._defer_media_callback(0, self._activate_selected_advanced_if_needed, source="show_selected")

    def close_page(self) -> None:
        """Compatibility close for tests and standalone pages; waits only bounded time."""
        self.begin_close_page()
        close_thread = self._close_thread
        is_alive = getattr(close_thread, "is_alive", None)
        if (
            close_thread is not None
            and callable(is_alive)
            and is_alive()
            and threading.current_thread() is not close_thread
        ):
            close_thread.join(timeout=8.0)

    def begin_close_page(self) -> float:
        """Make close visible immediately, then finish process cleanup off the GUI thread."""
        from .live_edit import detach
        detach(self)
        if self._close_requested:
            return float(self.last_close_profile.get("visible_response_ms", 0.0))
        if getattr(self, '_caption_split_session', None) is not None:
            self._cancel_bound_caption_editor(trigger='page_close')
        from .library_resume import remember
        remember(self)
        close_desk(self)
        self._listen_shutdown()
        self._close_requested = True
        self._retire_caption_clock()
        self._retire_ai_variant_previews(project_closed=True)
        self._retire_project_panels()
        panels = getattr(self, 'panel_layout', None)
        workspace_store = panels.store if panels is not None else None
        link = getattr(getattr(self.timeline, '_thumbnails', None), 'index_link', None)
        if link:
            self.timeline._thumbnails.close()
        # No first-edit handoff remains. Stop this page's deferred load
        # sweep before pumping events during teardown; a later load_started()
        # acquires a fresh hold. The normal GUI collector remains active.
        self._project_heap.close()
        self._retire_review_publication()
        if getattr(self, '_shot_review', None) is not None:
            from .shot_review_ui import dispose
            dispose(self)
        # Keep the previous recovery checkpoint until the final writer has
        # finished. Clearing it on the GUI forces a cold full serialization.
        from ..projects.close_recovery import confirm_retry, finish_recovery, retry_from_cleanup
        managed_exit = getattr(self.window(), '_studio_close_pending', False) is True
        session_id = self._autosave_session_id
        closing = getattr(self.project, 'project_id', ''), self.project_path or None
        # 2026-12-04 (user): the SAM 2.1 object mask worker is NOT stopped here any more. This runs
        # when a project is switched or the user goes home, and stopping it meant another ten-second
        # model load on the next selection. It goes when the application quits
        # (object_mask_ui._close_engine_with_app), after 30 idle minutes, or by the panel's
        # 「释放显存」 button.
        cut_preview = getattr(self, '_cut_preview', None)
        if cut_preview is not None:
            cut_preview.close()
        self._retire_library_work()
        export = getattr(self, 'export_workspace', None)
        if export is not None:
            export.release_preview()
        from .studio_analysis_request import cancel_analysis
        cancel_analysis(self)
        analysis_workers = tuple(getattr(self, "_analysis_workers", ()))
        scene = getattr(self, '_caption_scene', None)
        if scene is not None: scene.close()
        self.video.clear_caption_boundaries()
        self._playback_gc_budget.close()
        caption_cache=getattr(self,'_caption_playback_cache',None)
        caption_threads = [thread for thread in getattr(self, '_retired_caption_threads', ()) if thread.is_alive()]
        if caption_cache is not None:
            caption_cache.close()
            worker = getattr(caption_cache, 'worker_thread', lambda: None)()
            if worker is not None and worker.is_alive() and worker not in caption_threads:
                caption_threads.append(worker)
        self._retired_caption_threads = []
        pixel_cache=getattr(self,'_caption_pixel_cache',None)
        if pixel_cache is not None:pixel_cache.close()
        runner=getattr(self,'_live_raster_runner',None)
        if runner is not None:runner.close()
        thumbnails=getattr(getattr(self,'timeline',None),'_thumbnails',None)
        if callable(getattr(thumbnails,'close',None)):thumbnails.close()
        probe_cancel=getattr(self,"_ai_provider_probe_cancel",None)
        if probe_cancel is not None:probe_cancel.set()
        self._ai_provider_probe_generation+=1
        started = perf_counter()
        # 2026-09-07（双轨轮）：清理线程必须在任何 WMF 拆解开始**之前**孵化。
        # 在 video_compositor.clear() 的媒体会话终结窗口里新建 Python 线程会与
        # WMF 回调编组争用 GIL，形成不可恢复的楔死（close 永不完成、后续任何
        # Python 线程无法 bootstrap）。线程先起来等交接事件，GUI 拆解完再放行。
        handover = threading.Event()
        handover_state: dict[str, object] = {}
        from .page_lifetime import PageRetirement
        retirement = PageRetirement(self) if isinstance(self, SubtitleStudioPage) else None

        def cleanup() -> None:
            handover.wait()
            if workspace_store is not None:
                workspace_store.flush()
            # Decode/provider cancellation is cooperative. Join only on this
            # cleanup thread; parentless retained workers cannot die with UI.
            analysis_workers_alive = 0
            for analysis_worker in analysis_workers:
                try:
                    if not analysis_worker.wait(3000):
                        analysis_workers_alive += 1
                except RuntimeError:  # already finished and deleted on GUI
                    pass
            autosave_revision = handover_state.get("autosave_revision")
            autosave_path = handover_state.get("autosave_path")
            detached_player = handover_state.get("detached_player")
            phases: dict[str, float | str | bool] = {"analysis_workers_alive": analysis_workers_alive}
            cleanup_started = perf_counter()

            # Retired project previews can still be finishing a font operation.
            # Wait here, off the GUI thread, before interpreter shutdown.
            caption_deadline = time.monotonic() + 5.0
            for worker in caption_threads:
                if worker is not threading.current_thread() and worker.is_alive():
                    worker.join(timeout=max(0.0, caption_deadline - time.monotonic()))
            phases['caption_threads_alive'] = sum(worker.is_alive() for worker in caption_threads)

            def cleanup_step(step: str) -> None:
                # Keep the last safe teardown boundary visible when a native
                # multimedia backend fails during process shutdown.
                self._studio_trace("CLOSE_CLEANUP_STEP", step=str(step))

            def phase(name: str, phase_started: float) -> None:
                phases[name] = round((perf_counter() - phase_started) * 1000.0, 3)

            phase_started = perf_counter()
            cleanup_step("ass_begin")
            ass_actor = self._ass_actor
            self._ass_actor = None
            self._ass_worker_running = False
            if ass_actor is not None:
                ass_actor.close()
            phase("ass_shutdown_ms", phase_started)

            phase_started = perf_counter()
            cleanup_step("autosave_begin")
            def write_final():
                from ..projects.unified_background import BackgroundRevision
                if isinstance(autosave_revision, BackgroundRevision) and save_autosave is _ORIGINAL_SAVE_AUTOSAVE:
                    from ..projects.unified_storage import save_shutdown_recovery
                    return save_shutdown_recovery(autosave_revision, autosave_path, session_id)[1]
                revision = (autosave_revision.resolve() if isinstance(autosave_revision, BackgroundRevision)
                            else autosave_revision)
                if save_autosave is not _ORIGINAL_SAVE_AUTOSAVE:
                    save_autosave(revision, autosave_path)
                    return {}
                _, timings = save_autosave_revision(revision, autosave_path, session_id=session_id)
                return timings

            if handover_state.get('capture_failure'):
                phases['autosave_status'] = handover_state['capture_failure']
                phases['autosave_discard_confirmed'] = managed_exit
            finish_recovery(self._autosave_thread, self._autosave_write_lock,
                            write_final if autosave_revision is not None else None, session_id, phases,
                            retry=(lambda message: retry_from_cleanup(self, message)) if managed_exit else None)
            from ..projects.recognition_evidence_store import let_go
            let_go(*closing)
            phase("autosave_shutdown_ms", phase_started)

            phase_started = perf_counter()
            cleanup_step("provider_begin")
            phases["provider_idle"] = GLOBAL_PROVIDER_SERVICE.shutdown(timeout=1.0)
            phase("provider_shutdown_ms", phase_started)

            phase_started = perf_counter()
            cleanup_step("proxy_begin")
            phases["proxy_idle"] = GLOBAL_MEDIA_SERVICE.wait_for_idle(timeout=1.0)
            phase("proxy_shutdown_ms", phase_started)

            phase_started = perf_counter()
            cleanup_step("waveform_begin")
            with self._waveform_inflight_lock:
                waveform_threads = tuple(self._waveform_threads)
            waveform_deadline = time.monotonic() + 1.0
            for worker in waveform_threads:
                if worker is threading.current_thread() or not worker.is_alive():
                    continue
                worker.join(timeout=max(0.0, waveform_deadline - time.monotonic()))
            phases["waveform_threads_alive"] = sum(
                worker.is_alive() for worker in waveform_threads
            )
            phase("waveform_shutdown_ms", phase_started)

            phase_started = perf_counter()
            cleanup_step("renderer_begin")
            try:
                self._advanced_preview_cache.renderer_service.shutdown(timeout=2.0)
            except Exception as exc:
                phases["renderer_status"] = f"failed:{type(exc).__name__}"
            advanced_thread = self._advanced_preview_thread
            if (
                advanced_thread is not None
                and advanced_thread.is_alive()
                and threading.current_thread() is not advanced_thread
            ):
                advanced_thread.join(timeout=1.0)
            phases["advanced_thread_alive"] = bool(
                advanced_thread is not None and advanced_thread.is_alive()
            )
            phase("renderer_shutdown_ms", phase_started)

            phase_started = perf_counter()
            cleanup_step("audio_begin")
            if hasattr(self, "audio_engine"):
                phases["audio_idle"] = self.audio_engine.wait_for_shutdown(timeout=1.5)
                phases["audio_state"] = str(
                    self.audio_engine.telemetry_snapshot().get("state", "")
                )
            phase("audio_shutdown_ms", phase_started)

            phase_started = perf_counter()
            cleanup_step("mpv_begin")
            if detached_player is not None:
                try:
                    detached_player.close()
                except Exception as exc:
                    phases["mpv_status"] = f"failed:{type(exc).__name__}"
            phase("mpv_shutdown_ms", phase_started)
            journal = handover_state.get("timing_journal")
            if journal is not None:
                journal.close()
            cleanup_step("complete")
            phases["cleanup_total_ms"] = round(
                (perf_counter() - cleanup_started) * 1000.0, 3
            )
            self.last_close_profile.update(phases)
            self._close_complete = True
            self._studio_trace("CLOSE_CLEANUP_COMPLETE", **phases)
            try:
                self.close_ready_signal.emit(dict(self.last_close_profile))
            except RuntimeError:
                pass
            if retirement is not None:
                retirement.cleanup_finished()
        # Hatch BEFORE any WMF teardown below; it idles on the handover event.
        self._close_thread = threading.Thread(
            target=cleanup, daemon=True, name="studio-close-cleanup"
        )
        self._close_thread.start()

        def close_checkpoint(step: str) -> None:
            self._studio_trace(
                "CLOSE_RESPONSE_STEP",
                step=str(step),
                elapsed_ms=round((perf_counter() - started) * 1000.0, 3),
            )
            if os.environ.get("TWOBYTEASR_CLOSE_GIL_PROBE") == "1":
                import threading as _threading

                probe = _threading.Thread(target=lambda: None, daemon=True)
                probe.start()
                probe.join(timeout=1.0)
                with open(
                    os.path.join(os.environ["LOCALAPPDATA"], "close-gil-probe.log"),
                    "a", encoding="utf8",
                ) as fh:
                    fh.write(
                        f"{'OK' if not probe.is_alive() else 'WEDGED'} step={step} "
                        f"elapsed={round((perf_counter() - started) * 1000.0, 1)}ms\n"
                    )

        close_checkpoint("begin")
        search = getattr(self, "_recording_search", None)
        if search is not None:
            search.close()
        self._resource_governor.set_dragging(False)
        self._resource_governor.set_playback(False)
        self._cancel_media_ingest()
        close_checkpoint("resources_cancelled")
        if hasattr(self, 'source_monitor'):
            self.source_monitor.shutdown()
        if hasattr(self, 'media_pool_panel'):
            self.media_pool_panel.shutdown()
        active_seek = getattr(self.video, "_active_seek_trace", None)
        if isinstance(active_seek, dict):
            self.video._expire_seek_trace(
                int(active_seek.get("generation", -1)),
                reason="page closing",
            )
        ai_cancel = getattr(self, "_ai_cancel_event", None)
        if ai_cancel is not None:
            ai_cancel.set()
        drafts = getattr(self, '_theme_draft_coordinator', None)
        if drafts is not None:
            drafts.invalidate()
        provider_cancelled = GLOBAL_PROVIDER_SERVICE.cancel_all()
        proxy_cancelled = GLOBAL_MEDIA_SERVICE.cancel_all()
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        optimize_cancelled = GLOBAL_INDEXED_MEDIA.cancel_all()
        close_checkpoint("services_cancelled")
        for timer_name in (
            "_initial_preview_timer", "_preview_timer", "_edit_preview_timer",
            "_transform_preview_timer", "_advanced_preview_timer",
            "_advanced_preview_publish_timer", "_advanced_seek_timer",
            "_autosave_timer", "_visual_update_timer", "_manual_learning_timer",
            "_style_debounce_timer", "_recognition_runtime_timer", "_reverse_timer",
        ):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()
        close_checkpoint("timers_stopped")
        with self._advanced_preview_condition:
            self._advanced_preview_worker_stopping = True
            self._advanced_preview_pending_job = None
            self._advanced_preview_condition.notify_all()
        close_checkpoint("preview_worker_stopping")
        if hasattr(self, "advanced_cue_overlay"):
            self.advanced_cue_overlay.hide()
            self.advanced_cue_overlay.close()
        close_checkpoint("advanced_overlay_closed")
        if hasattr(self, "video_compositor"):
            self.video_compositor.clear()
            close_checkpoint("compositor_cleared")
            self.video_compositor.close()
        close_checkpoint("compositor_closed")
        if hasattr(self, "audio_engine"):
            self.audio_engine.request_shutdown()
        close_checkpoint("audio_shutdown_requested")
        self._visual_ownership.commit(VisualOwner.NONE)
        self.video.set_native_subtitle_visible(False)
        if hasattr(self, "position_overlay"):
            self.position_overlay.hide()
        close_checkpoint("visuals_revoked")
        detached_player = self.video.detach_player_for_close()
        close_checkpoint("player_detached")
        autosave_revision = None
        autosave_path = self.project_path
        capture_started = perf_counter()
        stamp = (id(self.project), self._autosave_generation)
        if (self.project and self.__dict__.get("_discarded_recovery_stamp") != stamp
                and (not self.undo_stack.isClean() or self._recovered_autosave_pending)):
            while True:
                try:
                    from ..projects.unified_background import capture_recovery
                    self._capture_studio_state()
                    autosave_revision = capture_recovery(self, self.project, self._autosave_generation + 1)
                    break
                except Exception as exc:
                    bind_text(self.save_state, '关闭前自动保存失败: {exc}', property='toolTip', exc=exc)
                    if managed_exit and confirm_retry(str(exc)):
                        continue
                    handover_state['capture_failure'] = f'failed:{type(exc).__name__}'
                    break
        capture_ms = (perf_counter() - capture_started) * 1000
        close_checkpoint("persistence_captured")
        if panels is not None:
            # Recovery needs the live dock sizes and panel visibility.
            panels.prepare_close()
        app = QApplication.instance()
        if app is not None and self._event_filter_installed:
            unlisten_app_events(self)
            self._event_filter_installed = False
        if app is not None and self._focus_signal_connected:
            try:
                app.focusChanged.disconnect(self._restore_edit_card_focus)
            except (RuntimeError, TypeError):
                pass
            self._focus_signal_connected = False
        if app is not None and self._native_key_filter is not None:
            app.removeNativeEventFilter(self._native_key_filter)
            self._native_key_filter = None
        visible_response_ms = (perf_counter() - started) * 1000.0
        self.last_close_profile = {
            "autosave_snapshot_ms": round(capture_ms, 3),
            "visible_response_ms": round(visible_response_ms, 3),
            "provider_cancelled": float(provider_cancelled),
            "proxy_cancelled": float(proxy_cancelled),
        }
        self._studio_trace(
            "CLOSE_RESPONSE",
            visible_response_ms=round(visible_response_ms, 3),
            provider_cancelled=provider_cancelled,
            proxy_cancelled=proxy_cancelled,
        )

        # Capture any pending edit first. Keep the project and save revision
        # alive while the existing cleanup thread drains the last journal writes.
        handover_state.update(
            timing_journal=self._detach_project_observers(),
            autosave_revision=autosave_revision,
            autosave_path=autosave_path,
            detached_player=detached_player,
        )
        handover.set()
        return visible_response_ms
