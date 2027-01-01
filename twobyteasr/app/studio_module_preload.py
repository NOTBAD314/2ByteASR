"""Import Studio on the GUI thread, one dependency group per event-loop turn.

Imports stay serialized with GUI imports; there is no background Qt import
or module-lock race. Already loaded modules consume no additional turn.
"""
import sys
import time
from collections import deque

from PySide6.QtCore import QObject, QTimer, Signal


BUILD_MODULES = (
    'studio.gui_thread_handoff', 'diagnostics.gui_stall_watchdog', 'studio.studio_performance',
    'playback.playback_gc_budget', 'projects.editor_recovery', 'projects.evidence_idle_check',
    'studio.interaction_runtime', 'studio.studio_workspace', 'cover.cover_label',
    'design.bunny_moves', 'subtitle_rules.chinese_script', 'studio.studio_chinese_script',
    'design.rich_menu', 'studio.translation_actions', 'caption_style.bilingual_layout',
    'studio.studio_bilingual', 'media.link_choices', 'app.link_download_widgets', 'app.link_quick_card',
    'studio.studio_media_availability', 'diagnostics.support_dialog', 'studio.usage_dialog',
    'studio.studio_task_panel', 'studio.studio_punctuation', 'studio.studio_ai_menu',
    'recognition.range_recognition', 'studio.studio_range_recognition', 'studio.video_viewport',
    'studio.native_video_region', 'rendering.overlay_session', 'playback.audio_process',
    'playback.video_decode_pipe', 'playback.video_compositor', 'playback.secondary_video_process',
    'playback.secondary_video', 'playback.platform_audio', 'playback.audio_recovery',
    'studio.caption_editor_window', 'timeline.source_selection', 'studio.source_media_cache',
    'studio.legacy_source_monitor', 'studio.studio_source_monitor', 'studio.review_strip_widgets',
    'caption_style.text_marks', 'studio.caption_text_tools', 'studio.studio_translation_edit',
    'caption_design.theme_local_polish', 'caption_design.theme_application_ui',
    'rendering.platform_browser', 'recognition.cue_word_alignment', 'caption_style.word_animation',
    'caption_style.motion_application', 'caption_style.motion_controls_ui',
    'caption_style.motion_inspector_ui', 'caption_style.motion_timeline_ui',
    'caption_style.style_application', 'caption_style.scoped_style', 'caption_style.scoped_preset',
    'caption_style.caption_layer_transform', 'caption_style.scoped_transform', 'studio.presentation_scope',
    'studio.video_inspector_widgets', 'caption_style.caption_group_transform',
    'caption_style.caption_transform_panel', 'timeline.studio_transitions', 'studio.studio_transition_ui',
    'timeline.studio_media_commands', 'studio.video_filmstrip', 'studio.media_pool_view',
    'studio.studio_media_pool_ui', 'studio.tool_tab_bar', 'studio.project_range_ui',
    'timeline.studio_track_delete', 'studio.toolbar_audio_buttons', 'studio.gain_scale',
    'studio.gain_fader', 'playback.project_loudness', 'diagnostics.audio_diagnostic_marker',
    'studio.project_loudness_panel', 'studio.timeline_zoom_slider', 'exports.frame_export_ui',
    'cover.cover_document', 'cover.cover_studio',
    # The finished build and the project library's first entry.
    'design.loading_font', 'design.studio_qss', 'design.candy_chrome_qss', 'design.task_panel_qss',
    'design.usage_dialog_qss', 'design.native_visibility_commit', 'diagnostics.save_trace',
    'playback.avsync', 'projects.persistence_queue', 'projects.studio_save',
    'providers.request_operations', 'recognition.speaker_roles', 'studio.source_timeline_drop',
    'studio.studio_bunny_entry', 'studio.studio_readiness', 'studio.studio_shortcut_actions',
    'studio.studio_timing_preview', 'studio.studio_toolbar_layout', 'studio.timeline_add_track',
    'studio.timeline_overview', 'studio.timeline_scrub', 'timeline.studio_track_gain',
    'studio.timeline_track_gain', 'studio.transport_cursor_overlay',
    # 2026-12-16: the first Ctrl+Space would wait for these.
    'studio.ai_palette_ui', 'studio.palette_match', 'studio.palette_aliases', 'studio.palette_place',
    'studio.palette_effects', 'studio.palette_places',
)

MODULES = (
    'rendering.ass_compile_actor', 'playback.audio_playback_graph', 'rendering.advanced_preview',
    'providers.provider_service', 'glossary.glossary_learning', 'timeline.studio_commands',
    'caption_design.visual_design_graph', 'playback.playback_clock', 'playback.audio_engine',
    'timeline.media_time', 'playback.waveform_cache',
    'caption_design.studio_ai', 'projects.studio_revisions',
    'caption_style.font_system', 'studio.studio_hub', 'studio.studio_sentence_refine_ui',
    'studio.studio_cue_controller', 'projects.studio_project_controller', 'studio.studio_review_ui',
    'caption_style.studio_style_controller', 'studio.studio_advanced_flow', 'studio.studio_ai_flow',
    'studio.studio_ass_flow', 'studio.studio_canvas_edit', 'studio.studio_edit_assembly',
    'studio.studio_media_flow', 'studio.studio_playback_flow', 'studio.studio_project_flow',
    'caption_style.studio_style_panel', 'studio.studio_video_flow', 'studio.studio_cue_table',
    'caption_style.studio_fill_editors', 'caption_style.studio_font_combo', 'rendering.studio_live_canvas',
    'caption_style.studio_motion_browser', 'studio.studio_position_overlay', 'studio.studio_shortcuts',
    'studio.studio_speaker_manager', 'studio.studio_timeline', 'studio.studio_video_canvas',
    # 2026-11-18: imported by StudioPage.__init__ and its workspace build
    # steps. Left to that moment they cost one compile/load each while the
    # loading card is up (a 211 ms construction step on a source run).
    # Before studio_ui: callers treat an imported studio_ui as "preloaded".
    *BUILD_MODULES,
    'studio.studio_ui',
)


# What the first opening of a project imports on its way, a dependency before what needs it (about 0.25 s,
# in the middle of building the editor). Loaded while the window has nothing to do (``idle_prepare``);
# an opening before that imports them itself, as it always did.
OPENING_MODULES = (
    # No export dialog or cover canvas is needed for a project click. Warm
    # these on the GUI thread only while Home, the library or Studio rests.
    'exports.studio_export_ui', 'cover.cover_render', 'cover.cover_canvas', 'cover.cover_editor',
    'studio.document_client', 'studio.unified_open', 'design.native_loading_cover', 'design.device_pixels',
    'design.painted_motion', 'design.transitions', 'design.mascot_assets', 'design.frame_clock',
    'app.bunny_events', 'app.onboarding', 'app.recent_project_checks', 'exports.subtitle_export_widgets',
    'puppet', 'system.windows_ipc', 'playback.mpv_graphics', 'playback.transition_motion',
    'playback.effect_shaders', 'playback.effect_device', 'puppet.physics', 'puppet.document',
    'puppet.store', 'playback.mpv_decode_guard', 'system.resident_worker', 'diagnostics.worker_faults',
    'diagnostics.process_diagnostics', 'exports.export_run_log', 'system.process_snapshot',
    'timeline.caption_revision_wire', 'playback.windows_poll_timer', 'projects.media_graph_integrity',
    'caption_style.style_cleanup', 'projects.color_names', 'recognition.background_lyrics',
    'projects.low_share_speakers', 'recognition.speaker_recovery', 'projects.source_span_repair',
    'subtitle_rules.sentence_refine_history', 'recognition.speech_coverage',
    'projects.project_open_preparation', 'projects.project_recovery_inspection',
    'timeline.caption_source_receipts', 'recognition.recognition_result', 'exports.export_timeline',
    'recognition.word_timing_provenance', 'recognition.cue_forced_alignment',
    'subtitle_rules.display_timing', 'caption_style.subtitle_visibility', 'recognition.recognition_input',
    'subtitle_rules.math_text', 'caption_style.collision_layout', 'caption_style.continuity_layout',
    'app.rounded_window', 'app.candy_chrome', 'app.candy_prompt', 'projects.project_recovery_dialog',
    'timeline.managed_caption_fields', 'projects.project_fields', 'projects.unified_projection',
    'glossary.listen_intent', 'glossary.listen_samples', 'glossary.listen_learning',
    'glossary.listen_outbox', 'projects.timing_journal', 'projects.compact_history',
    'projects.edit_journal', 'projects.caption_reclaim', 'studio.caption_ownership', 'app.film_parts',
    'app.film_recipes', 'app.film_facts', 'app.film_notes', 'app.film_places', 'app.film_guide',
    'storage.studio_settings', 'projects.project_summary', 'diagnostics.build_identity',
    'app.application_settings', 'studio.series_episode_prompt', 'app.bunny_progress', 'app.bunny_actions',
    'app.bunny_fx_tools', 'app.bunny_puppet_tools', 'app.bunny_subtitle_tools',
    'glossary.multilingual_terms', 'glossary.query_index', 'glossary.terminology',
    'timeline.studio_design_target', 'playback.audio_graph', 'playback.linked_preview',
    'timeline.audio_keyframes', 'playback.unified_plan', 'caption_style.effect_paints',
    'studio.canvas_visibility', 'caption_style.speaker_names', 'caption_style.resolved_caption_style',
    'caption_style.export_caption_metrics', 'caption_style.caption_text_layout',
    'caption_style.caption_font_faces', 'studio.selection_geometry', 'rendering.caption_scene',
    'rendering.caption_motion_preheater', 'rendering.caption_disk_cache', 'media.indexed_media',
    'exports.nested_render', 'rendering.caption_playback_cache', 'glossary.visual_emphasis',
    'playback.audio_readiness', 'diagnostics.publication_metrics', 'diagnostics.playback_metrics',
    'glossary.literal_automaton', 'media.danmaku_binding', 'studio.danmaku_transaction',
    'caption_style.speaker_labels', 'caption_design.theme_visual_bounds', 'subtitle_rules.qc_process',
    'studio.studio_qc_worker', 'projects.subtitle_consistency_ui', 'storage.studio_checkpoint',
    'projects.unified_storage', 'playback.cut_preview', 'playback.project_edl',
    'rendering.caption_motion_process', 'playback.playback_plan', 'timeline.media_lane_index',
    'timeline.held_pictures', 'timeline.text_split', 'recognition.boundary_grades',
    'timeline.studio_selection', 'app.bunny_resident', 'design.cover_qss', 'cover.cover_widgets',
    'cover.cover_pro_menu', 'projects.history_compaction', 'cover.cover_snap', 'cover.cover_font_picker',
    'subtitle_rules.stutter_cleanup',
)

# What the first edits, the first caption added and the first visit to a tool page import: up to 0.1 s
# inside one key press. Loaded after the others, also while an open project rests.
EDITING_MODULES = (
    'caption_style.motion_backdrop', 'design.card_grid', 'subtitle_rules.segmentation_review',
    'studio.rough_cut_decisions', 'studio.rough_paragraphs', 'media.sam2_engine', 'studio.sam2_setup',
    'playback.color_grading_engine', 'playback.looks_engine', 'playback.looks_catalog',
    'studio.looks_widgets', 'studio.looks_panel', 'studio.asset_vault_grid', 'rendering.overlay_buffer',
    'rendering.subtitle_raster_publisher', 'playback.video_decode_worker',
    'rendering.caption_window_revision', 'studio.field_projection', 'studio.native_intent',
    'studio.native_text', 'timeline.managed_handoffs', 'timeline.managed_view',
    'timeline.native_projection', 'studio.picture_editor_keys', 'studio.caption_proposals',
    'studio.field_batches', 'studio.managed_projection', 'studio.timing_proposal', 'timeline.caption_moves',
    'app.newbie_tasks', 'studio.splice_proposal', 'subtitle_rules.caption_sentence_ends',
    'timeline.caption_translation_splice', 'timeline.link_timing', 'timeline.managed_caption_split',
    'playback.native_playback', 'projects.timing_ranges', 'studio.studio_cut_preview',
    'timeline.audio_clip_trim', 'timeline.caption_translation_revision', 'timeline.studio_ripple_target',
    'timeline.media_clipboard', 'studio.media_clipboard', 'studio.shot_overlay',
    'studio.playback_selection_boxes', 'glossary.translation_terms',
    'subtitle_rules.translation_neighbours', 'timeline.cue_delta', 'studio.media_proposals',
    'recognition.speech_recovery_project', 'recognition.transcript_acceptance',
    'timeline.language_review_commands', 'timeline.speech_gap_commands', 'recognition.caption_arbitration',
    'recognition.cue_evidence_slice', 'recognition.model_execution', 'recognition.asr_source_evidence',
    'recognition.independent_review', 'recognition.source_candidate_mapping', 'subtitle_rules.english_text',
    'subtitle_rules.european_text', 'app.extension_events', 'glossary.glossary_autosave',
    'studio.studio_glossary_autosave', 'studio.object_mask_tool', 'cover.cover_snap.geometry',
    'cover.cover_snap.qt', 'studio.caption_seek_preparation', 'rendering.alpha_geometry',
    'subtitle_rules.machine_text_policy', 'studio.rehearsal', 'timeline.cut_ripple', 'timeline.cut_sheet',
    'timeline.cut_compile', 'timeline.caret_split', 'timeline.transition_command', 'caption_style.scope_faces',
    'caption_style.paint_patch', 'studio.project_defaults', 'studio.recognition_preview',
    'studio.studio_link_import', 'studio.studio_media_drop', 'timeline.clip_speed', 'timeline.razor_splice',
    'timeline.studio_snap_policy', 'timeline.clip_gain', 'timeline.caption_copy_command',
    'subtitle_rules.translation_split', 'studio.source_view_size', 'studio.text_edit_submission',
)


def import_module(name):
    """Import through builtins.__import__, which PySide wraps.

    2026-11-18: PySide reads a module's source the first time an import
    statement returns it (its __feature__ check). importlib.import_module
    skips that wrapper, so every preloaded module was still read later, at
    click time, by Studio's own ``from .x import y`` (6-15 ms each on a
    source run). Returns the module itself, like importlib.import_module.
    """
    return __import__(name, fromlist=('__name__',))


class StudioModulePreloader(QObject):
    ready = Signal()
    failed = Signal(str)

    # 2026-11-27 (user: entering the project library takes a while): while someone waits for
    # Studio (``urgent``), modules are loaded back to back for up to this long per turn, then one
    # 0 ms turn lets the loading card paint; idle warm-up keeps its 16 ms pause after each module.
    URGENT_SLICE_S = 0.030

    def __init__(self, parent=None, *, importer=None, modules=None, allowed=None, urgent=None):
        super().__init__(parent)
        self.importer = importer or import_module
        self.allowed = allowed or (lambda: True)
        self.urgent = urgent or (lambda: False)
        self.pending = deque(modules if modules is not None else ('twobyteasr.'+name for name in MODULES))
        self.completed = False
        self.timings = []
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._step)

    def start(self):
        if not self.completed and not self.timer.isActive():
            self.timer.start(0)

    def _step(self):
        if not self.allowed():
            self.timer.start(250)
            return
        began = time.perf_counter()
        while self.pending and sys.modules.get(self.pending[0]) is not None:
            module = sys.modules[self.pending[0]]
            if getattr(getattr(module,'__spec__',None),'_initializing',False):
                self.timer.start(16)
                return
            name = self.pending.popleft()
            if self.importer is import_module:
                # Loaded by another path: still let PySide do its one-time check now.
                import_module(name)
                if time.perf_counter() - began >= .008:
                    self.timer.start(0 if self.urgent() else 16)
                    return
        if not self.pending:
            self.completed = True
            self.ready.emit()
            return
        urgent = bool(self.urgent())
        turn = time.perf_counter()
        while self.pending:
            name = self.pending[0]
            began = time.perf_counter()
            try:
                self.importer(name)
            except Exception as error:
                self.failed.emit(f'{name}: {type(error).__name__}: {error}')
                return
            self.pending.popleft()
            self.timings.append(dict(module=name,ms=(time.perf_counter()-began)*1000))
            if not urgent or time.perf_counter() - turn >= self.URGENT_SLICE_S:
                break
        # Give posted paints and input a real turn between dependency groups.
        self.timer.start(0 if urgent else 16)
