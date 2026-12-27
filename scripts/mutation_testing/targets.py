"""高風險模組分組。順序就是優先序；同一檔案只算進第一個命中的分組。

``weight`` 決定抽樣時分到多少變異。Rust 分組由 rust.py 處理。
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass


@dataclass(frozen=True)
class Group:
    key: str
    title: str
    weight: int
    paths: tuple


T, P, S, R, G = "twobyteasr/timeline/", "twobyteasr/projects/", "twobyteasr/storage/", "twobyteasr/recognition/", "twobyteasr/glossary/"
SR, ST, E, PB = "twobyteasr/subtitle_rules/", "twobyteasr/studio/", "twobyteasr/exports/", "twobyteasr/playback/"
CS = "twobyteasr/caption_style/"

GROUPS = (
    Group("project_transaction", "工程交易（本倉庫由 Python 實作）", 5, (
        P + "studio_runtime_state.py", P + "studio_revisions.py", T + "studio_edit_commands.py")),
    Group("persistence", "工程持久化", 5, (
        P + "studio_project.py", P + "studio_save.py", P + "persistence_queue.py", P + "project_snapshot.py",
        P + "frozen_json_text.py", P + "autosave_deadline.py", P + "document_read.py", P + "save_ownership.py",
        S + "atomic_files.py", S + "guarded_publish.py", S + "settings.py", S + "studio_settings.py", P + "series_store.py")),
    Group("undo_redo", "Undo/Redo", 5, (
        T + "studio_commands.py", T + "cue_delta.py", T + "studio_media_commands.py", T + "clip_effect_command.py",
        T + "caption_copy_command.py", T + "speech_gap_commands.py", T + "speaker_cleanup.py", T + "subtitle_import_command.py",
        T + "sentence_refine_command.py", T + "language_review_commands.py")),
    Group("ripple_qw", "Q/W 與波紋刪除", 5, (
        T + "studio_ripple_target.py", T + "studio_clip_edit.py", T + "range_replace.py", T + "studio_track_delete.py")),
    Group("timeline_edit", "時間軸剪輯", 5, (
        T + "studio_edit_sequence.py", T + "razor_splice.py", T + "media_edit_time.py", T + "media_time.py",
        T + "audio_clip_trim.py", T + "caret_split.py", T + "freeze_frame.py", T + "frame_hold.py",
        T + "clip_composition_edit.py", T + "source_selection.py", T + "media_clipboard.py", T + "studio_transitions.py",
        T + "timeline_markers.py", T + "nested_sequences.py", T + "cut_compile.py", T + "studio_media_pool.py")),
    Group("track_lock_link", "軌道鎖定與多軌聯動", 5, (
        T + "link_timing.py", T + "studio_group_snap.py", T + "selection_scope.py", T + "studio_selection.py",
        T + "subtitle_track_drag.py", T + "studio_snap_policy.py", T + "layer_placement.py", T + "media_lane_index.py",
        T + "audio_stream_lanes.py", T + "timeline_cue_gesture.py")),
    Group("cue_identity", "字幕 ID 與字幕拼接", 5, (
        T + "caption_revision.py", T + "caption_interval_tree.py", T + "managed_caption_splice.py",
        T + "managed_caption_split.py", T + "managed_caption_fields.py", T + "studio_caption_timeline.py",
        T + "caption_tidy.py", T + "text_split.py", T + "managed_handoffs.py", T + "caption_revision_wire.py",
        T + "caption_source_receipts.py", ST + "caption_ownership.py")),
    Group("translation_commit", "翻譯提交", 5, (
        SR + "subtitle_translation.py", SR + "refined_translation.py", SR + "translation_alignment.py",
        SR + "translation_fidelity.py", T + "caption_translation_splice.py", T + "caption_translation_revision.py",
        SR + "recognition_translation.py", SR + "hymt_translation.py", ST + "translation_actions.py",
        ST + "studio_translation_edit.py", SR + "translation_split.py")),
    Group("time_mapping", "字幕與音訊時間映射", 5, (
        T + "clip_time_mapper.py", T + "studio_sequence_mapper.py", T + "caption_frame_time.py", T + "studio_timing.py",
        ST + "waveform_timing.py", R + "cue_evidence_slice.py", T + "interval_end_index.py")),
    Group("acoustic_time", "聲學時間", 4, (
        T + "acoustic_span.py", SR + "timing.py", SR + "display_timing.py", R + "cue_boundary_refine.py",
        R + "boundary_grades.py", R + "timing_evidence.py", R + "timing_ledger.py", R + "word_timing_provenance.py",
        R + "alignment_measurements.py", R + "cue_word_alignment.py", R + "cue_forced_alignment.py", SR + "pause_marks.py",
        SR + "karaoke_timing.py", SR + "subtitle_sync.py")),
    Group("ai_recovery", "AI 任務恢復", 5, (
        R + "task_journal.py", R + "delivery_checkpoint.py", R + "grouping_checkpoint.py", R + "partial_result.py",
        R + "processing_recovery.py", R + "recognition_recovery.py", R + "alignment_checkpoints.py",
        R + "firered_checkpoints.py", R + "structured_failure.py", R + "last_good_result.py",
        R + "paid_asr_cache.py", "twobyteasr/providers/cloud_asr_jobs.py", "twobyteasr/providers/adaptive_chunks.py",
        "twobyteasr/providers/audio_request_ranges.py", "twobyteasr/app/stage_retry_commit.py")),
    Group("keyframes", "關鍵幀與動畫", 4, (
        T + "pip_keyframes.py", T + "video_keyframes.py", T + "keyframe_modifiers.py", T + "audio_keyframes.py",
        T + "easing.py", CS + "caption_keyframes.py", CS + "caption_layer_transform.py", CS + "scoped_transform.py",
        CS + "caption_group_transform.py", CS + "bulk_transform_preparation.py", CS + "scoped_style.py",
        CS + "style_field_patch.py", CS + "bulk_style_preparation.py", CS + "resolved_caption_style.py",
        T + "clip_attributes.py", T + "parenting.py")),
    Group("export_boundary", "匯出邊界", 5, (
        E + "export_timeline.py", E + "video_seek_window.py", E + "native_frame_windows.py", E + "roughcut_windows.py",
        E + "parallel_export_policy.py", E + "export_validation.py", E + "srt_codec.py", E + "timeline_media.py",
        E + "mp4_frame_clock.py", E + "mp4_source_ranges.py", E + "render_chunks.py", E + "smart_gop.py",
        E + "static_caption_timeline.py", E + "static_caption_clock.py", E + "subtitle_formats_extra.py",
        E + "studio_render.py", E + "effect_range.py", E + "cut_interchange.py", E + "export_filtergraph.py",
        E + "av_validation.py", E + "studio_subtitle_export.py", E + "subtitle_snapshot.py")),
    Group("audio_gain", "音訊增益與播放映射", 4, (
        T + "track_gain_mixer.py", T + "studio_track_gain.py", T + "clip_gain.py", PB + "audio_graph.py",
        PB + "audio_playback_graph.py", PB + "audio_envelope.py", PB + "audio_ducking.py", PB + "project_edl.py",
        PB + "playback_plan.py", PB + "playback_clock.py", PB + "project_pcm.py", E + "audio_delivery.py",
        PB + "transport_coordinator.py", PB + "project_loudness.py")),
    Group("resource_reclaim", "取消、子程序與資源回收", 4, (
        P + "caption_reclaim.py", S + "storage_reclaim.py", E + "export_scratch.py", E + "stuck_watch.py",
        "twobyteasr/system/*process*.py", "twobyteasr/system/resident_worker.py", "twobyteasr/system/idle_pool.py",
        "twobyteasr/system/resource_governor.py", E + "studio_render_queue.py",
        R + "queue_process.py", R + "resident_worker.py", R + "model_lease.py", E + "subtitle_export_task.py",
        E + "video_export.py", E + "parallel_video_export.py")),
    Group("smart_proofread", "智慧聽校", 4, (
        G + "glossary_proofread.py", G + "proofread_constraints.py", G + "proofread_decisions.py", G + "proofread_retention.py",
        G + "proofread_rules.py", G + "proofread_policy.py", G + "proofread_groups.py", G + "proposal_safety.py",
        SR + "correction_safety.py", SR + "correction_verification.py", SR + "correction_risk.py", SR + "correction.py",
        SR + "proofread_identity.py", SR + "number_fidelity.py", SR + "subtitle_fidelity.py", SR + "ai_boundary_policy.py",
        SR + "sentence_refine.py", SR + "sentence_refine_contract.py", SR + "sentence_refine_ranges.py", SR + "cue_cleanup.py")),
    Group("personal_learning", "個人化學習與詞庫", 4, (
        G + "glossary_learning.py", G + "learning_review.py", G + "mapping_transaction.py", G + "glossary_autosave.py",
        G + "terminology.py", G + "terminology_support.py", G + "library_words.py", G + "term_editing.py",
        G + "domain_terms.py", G + "translation_terms.py", G + "multilingual_terms.py", G + "project_entity_confirmations.py",
        G + "term_batch.py", G + "smart_glossary.py", G + "glossary_words.py")),
    Group("cache", "快取", 4, (
        R + "cache.py", S + "runtime_cache.py", R + "shard_identity.py", E + "export_index_cache.py", E + "gpu_shader_cache.py",
        P + "project_read_cache.py", PB + "waveform_cache.py", PB + "rolling_audio_cache.py", "twobyteasr/media/*cache*.py",
        PB + "render_cache_*.py", ST + "source_media_cache.py", PB + "decoded_slots.py")),
    Group("file_recovery", "檔案恢復", 5, (
        P + "damaged_project.py", P + "editor_recovery.py", P + "edit_journal.py", P + "timing_journal.py",
        P + "project_recovery_inspection.py", P + "recovery_source_review.py", S + "kept_copy.py",
        P + "recognition_evidence_store.py", S + "project_stage_history.py", P + "project_dirty_guard.py", P + "project_disk.py",
        E + "subtitle_rescue.py")),
)
TITLES = {group.key: group.title for group in GROUPS}


def assign(paths):
    """{檔案: 分組鍵}；未列入分組的檔案不在結果裡。"""
    result = {}
    for group in GROUPS:
        for pattern in group.paths:
            for path in paths:
                if path not in result and (path == pattern or "*" in pattern and fnmatch.fnmatch(path, pattern)):
                    result[path] = group.key
    return result


def missing(paths):
    """分組裡寫了、但倉庫已經沒有的檔案（改名或刪除時要更新這裡）。"""
    known = set(paths)
    return [pattern for group in GROUPS for pattern in group.paths if "*" not in pattern and pattern not in known]
