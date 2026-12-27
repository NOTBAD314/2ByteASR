"""十五個重點模組與路徑的對照。一個檔案可以屬於多個模組，第一個是主要模組。

舊版（0.8.2 以前）的程式碼是扁平的 ``twobyteasr/*.py``；``canonical`` 依唯一的檔名把舊路徑對到現在的位置，
因此同一個檔案搬家前後的歷史會接在一起。
"""
from __future__ import annotations

import re

MODULES = ("時間軸", "字幕讀寫", "播放器", "AI校對", "斷句", "翻譯", "工程格式", "歷史", "快取", "匯出", "說話人", "音訊",
           "背景任務", "UI事件", "封裝")

_P = r"^twobyteasr/(?:\w+/)?"
RULES = [
    ("封裝", r"^(installer|launcher|packaging|licenses|\.github|scripts/(build|setup|bootstrap|collect|environment|apply|make|package|release|check_release|audit_public|download_models|verify_install)|"
             r"Dockerfile|compose|requirements|dependencies|setup_|download_models|2byteasr_version|SOURCE_|SHA256)|^twobyteasr/container/|"
             + _P + r"(deployment|environment\w*|python_runtime_identity|python_startup|pyside_import_check|macos\w*|platform_\w+|runtime_(paths|registry|package\w*|download\w*)|"
             r"windows_(ipc|native)\w*|update\w*|micro_upgrade|build_identity|download_sources|repository_download|model_integrity|project_file_association|browser_helper_(setup|release)|browser_native_host|main_ui_branding)\.py"),
    ("快取", _P + r"\w*(cache|prefetch|preheat|kept_copy|prerender|runtime_usage|storage_reclaim|disk_cache|paint_store|decoded_slots)\w*\.py"),
    ("歷史", _P + r"\w*(history|edit_journal|timing_journal|clipboard|studio_revisions|caption_revision|studio_commands|studio_edit_commands|undo|receipts)\w*\.py"),
    ("說話人", r"^(extract_target_speaker|register_host_voiceprint|speaker_embed_worker)\.py|" + _P + r"\w*(speaker|voiceprint|diariz)\w*\.py"),
    ("翻譯", _P + r"\w*(translat|bilingual|hymt|multilingual|onscreen_text)\w*\.py"),
    ("匯出", r"^twobyteasr/exports/|" + _P + r"(export_\w+|\w+_export|renderer_export_temp|static_export_cache|studio_finish_flow)\.py"),
    ("字幕讀寫", _P + r"\w*(srt|subtitle_(import|formats|json|metadata|export|file|snapshot|text_options|rescue|sync|diff|lineage)|recognition_subtitles|studio_subtitle_export|export_subtitle|ass_(compiler|projection|caption|collision|compile)|subtitle_core|supplement_import|studio_ass_flow|studio_danmaku|caption_integrity)\w*\.py|^subtitle_core\.py|^twobyteasr/(subtitle_rules/)?output\.py"),
    ("音訊", _P + r"\w*(audio|loudness|waveform|gain|vocal|pcm|stem_|vad|dubbing|sound|ducking|spectrogram|live_audio|quiet_cut|htdemucs)\w*\.py|^firered_vad"),
    ("斷句", _P + r"\w*(grouping|segmentation|sentence_refine|line_break|display_timing|display_continuity|cue_cleanup|number_fidelity|subtitle_fidelity|japanese_morphology|english_refine|english_text|english_cue|korean|european|intra_phrase|caption_split|text_split|caret_split|pause_marks|word_tags|text_rules|language_rules|caption_tidy)\w*\.py"),
    ("AI校對", r"^twobyteasr/glossary/|" + r"^(?!twobyteasr/(?:caption_design|app|cover|puppet)/)(?!.*shot_review)" + _P[1:] + r"\w*(correction|polish|proofread|review|pronoun|variant|stutter|current_issues|studio_qc|qc_process|find_replace|term_|ai_cleanup|punctuation|text_cleanup|text_similarity|script_match|machine_text)\w*\.py"),
    ("播放器", r"^twobyteasr/playback/|^twobyteasr/rendering/|" + _P + r"(canvas_\w+|native_video_region|video_viewport|studio_(playback|qt_preview|video_canvas|source_monitor|cut_preview|rolling|mpv|loading|position_overlay|performance)\w*|transport_\w+|preview_\w+|playback_\w+|\w*seek\w*|source_media\w*|video_filmstrip|legacy_source_monitor|picture_editor_keys|recognition_preview|mpv\w*)\.py"),
    ("工程格式", r"^twobyteasr/projects/|^twobyteasr/storage/|" + _P + r"(studio_project\w*|workspace_store|series_\w+|project_\w+|studio_workspace|space_rows|sample_project|recent_project\w*)\.py"),
    ("時間軸", r"^twobyteasr/timeline/|" + _P + r"(timeline_\w+|studio_timeline|studio_video_track|studio_track\w*|studio_clip\w*|clip_\w+|media_clip\w*|razor\w*|keyframe_\w+|transition_\w+|layer_cards|nested_sequence_ui|rough_cut_timeline|studio_geometry|studio_edit_assembly|palette_place\w*|source_timeline_drop|selection_geometry|anchor_compensation|studio_transition_ui|timing_parts|karaoke_timing|studio_timing_preview|studio_batch_timing|studio_exact_timing)\.py"),
    ("背景任務", r"^[a-z0-9_]+_worker\.py|^(auto_asr|moss_firered_pipeline)\.py|^twobyteasr/(recognition|providers|local_models|media|system)/|"
                + _P + r"(pipeline_worker|background_\w+|dialog_workers|persistence_queue|link_\w+|stage_retry\w*|completion_\w+|execution_\w+|studio_(full|range)_recognition|studio_reasr\w*|studio_realign|studio_link_import|studio_task\w*|studio_subtitle_tasks|\w+_worker|\w+_process|\w+_job)\.py"),
    ("UI事件", r"^twobyteasr/(app|design|studio|cover|caption_style|caption_design|puppet)/|" + _P + r"(ui|home_\w+|main_ui\w*|\w+_ui|\w+_dialog|\w+_widgets|i18n\w*)\.py"),
]
_COMPILED = [(name, re.compile(rule)) for name, rule in RULES]


def modules_of(path: str) -> list[str]:
    found = [name for name, rule in _COMPILED if rule.search(path)]
    if "背景任務" in found and found[0] != "背景任務" and re.match(r"^twobyteasr/(recognition|media)/", path) and found[0] in ("音訊",):
        return found
    # 「UI事件」只在沒有更具體的歸屬時才算主要模組，但仍保留為次要歸屬。
    return found or ["其他"]


def product(path: str) -> bool:
    """正式程式（不含測試、驗收腳本、文件、第三方）。"""
    return path.endswith(".py") and (
        (path.startswith("twobyteasr/") and not path.startswith("twobyteasr/acceptance/"))
        or ("/" not in path and not path.startswith(("test_", "conftest")))
        or path.startswith("native/"))


def canonical_map(old_paths, head_paths):
    """{舊路徑: 現在的路徑}：只在檔名唯一時對應，找不到就保留原路徑。"""
    head_paths = set(head_paths)
    by_name = {}
    for path in head_paths:
        by_name.setdefault(path.rsplit("/", 1)[-1], []).append(path)
    out = {}
    for path in old_paths:
        if path in head_paths:
            out[path] = path
            continue
        candidates = [p for p in by_name.get(path.rsplit("/", 1)[-1], ()) if p.startswith("twobyteasr/") == path.startswith("twobyteasr/")]
        out[path] = candidates[0] if len(candidates) == 1 else path
    return out
