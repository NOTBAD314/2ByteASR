"""Compatibility facade and shared runtime configuration for 2ByteASR.

Stage implementations live in ``twobyteasr`` modules.  This file keeps the historical
public API used by the launcher, tests, and pipeline while configuration remains in
one place during the incremental migration.
"""

import copy
import hashlib
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import uuid
import warnings
import wave
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict
from difflib import SequenceMatcher
from statistics import median


from twobyteasr.recognition import reporting as task_reporting
from twobyteasr.providers.llm_config import (
    endpoint_from_settings,
    read_secret_value,
    save_api_keys,
    secrets_path,
    validate_endpoint,
)
from twobyteasr.recognition.transcript_data import SpeechSegment, SubtitleCue, WordUnit
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.recognition.run_context import get_runtime_context
from twobyteasr.storage.settings import load_runtime_settings, save_runtime_settings


warnings.filterwarnings(
    "ignore",
    message=r"urllib3 .*doesn.*match a supported version!",
)
warnings.filterwarnings(
    "ignore",
    message=r"pkg_resources is deprecated as an API.*",
    category=UserWarning,
)


# ==========================================
# 配置区
# ==========================================
from twobyteasr.app.recognition_entry import settings_for_runtime
from twobyteasr.recognition.pipeline_defaults import (
    PIPELINE_BUILD_ID, STARTUP_SELF_TEST_ID, AUDIO_SAMPLE_RATE, TIMELINE_FPS, FIRERED_CHUNK_SECONDS,
    FIRERED_CHUNK_STEP_SECONDS, FIRERED_NORMAL_TOKEN_SECONDS, FIRERED_LONG_TOKEN_TAIL_SECONDS,
    FIRERED_TEXT_ALIGNMENT_PAD_SECONDS, FIRERED_EFFECTIVE_TOKEN_OUTSIDE_TOLERANCE_SECONDS,
    QWEN_ASR_CHUNK_SECONDS, QWEN_ASR_API_CHUNK_SECONDS, QWEN_ASR_AUDIO_PAD_SECONDS,
    QWEN_ASR_MAX_NEW_TOKENS, QWEN_ASR_TEXT_ALIGNMENT_PAD_SECONDS, QWEN_ASR_ALTERNATE_MIN_SIMILARITY,
    CONTENT_DOMAIN_HINT, SUBTITLE_SUPPRESSED_PHRASES, SUBTITLE_INTERJECTION, HARD_GAP_SECONDS, INTERNAL_HARD_GAP_SECONDS,
    PROTECTED_SOURCE_GAP_SECONDS, TWO_CHARACTER_MERGE_MAX_GAP_SECONDS, PROTECTED_SOURCE_SHORT_CHARS,
    SINGLE_CHARACTER_MERGE_MAX_GAP_SECONDS, MAX_SUBTITLE_SECONDS, PREFERRED_MAX_SUBTITLE_CHARS,
    MAX_SUBTITLE_CHARS, COMPLETE_PHRASE_SOFT_MAX_CHARS, MAX_RAW_SEGMENT_CHARS, REAL_PAUSE_HINT_SECONDS,
    VAD_ONSET_SNAP_MIN_LEAD_SECONDS, VAD_ONSET_SNAP_MAX_LEAD_SECONDS, VAD_ONSET_CONTAINMENT_PAD_SECONDS,
    MIN_SUBTITLE_SECONDS, PHONETIC_MAX_DISTANCE, BOUNDARY_VAD_THRESHOLD, BOUNDARY_VAD_MIN_SPEECH_MS,
    BOUNDARY_VAD_MIN_SILENCE_MS, BOUNDARY_VAD_MIN_GAP_SECONDS, BOUNDARY_VAD_LOOKBACK_SECONDS,
    BOUNDARY_VAD_SHORT_GAP_ONSET_LEAD_SECONDS, MAX_CUE_HOLD_GAP_SECONDS, MAX_HELD_SUBTITLE_SECONDS,
    ISOLATED_CUE_TAIL_SECONDS, SHORT_DISPLAY_GAP_BRIDGE_SECONDS, EDITORIAL_OMITTABLE_SINGLE_CHARACTERS,
    INTERNAL_BOUNDARY_MAX_SHIFT_SECONDS, INTERNAL_BOUNDARY_MIN_VAD_SILENCE_RATIO,
    FIRERED_TIMELINE_MAX_START_SHIFT_SECONDS, FIRERED_TIMELINE_MAX_END_SHIFT_SECONDS,
    CACHE_SCHEMA_VERSION, CACHE_MAX_AGE_DAYS, CACHE_STAGE_VERSIONS, POLISH_LOGIC_VERSION,
    GROUP_LOGIC_VERSION, TIMING_LOGIC_VERSION, REVIEW_MAX_ITEMS, REVIEW_LOW_CONFIDENCE,
    REVIEW_FAST_CHARS_PER_SECOND, REVIEW_TIMING_DIFFERENCE_SECONDS, TARGET_RAW_SEGMENT_CHARS,
    MIN_BALANCED_SEGMENT_CHARS, API_BATCH_MAX_CHARS, API_BATCH_MAX_CUES, POLISH_BATCH_MAX_CUES,
    API_RETRIES, GROUPING_API_RETRIES, GROUPING_API_TIMEOUT_SECONDS, GROUP_API_BATCH_MAX_CHARS,
    GROUP_API_BATCH_MAX_CUES, MID_WORD_MOVE_MAX_GAP_SECONDS, FALLBACK_COMFORT_MAX_CHARS,
    NORMALIZE_MAX_CHARS_PER_SECOND, SECOND_PASS_GROUP_VALIDATION, API_TIMEOUT_SECONDS,
    LEGITIMATE_REPEATED_VOCALS, MAX_GAP_MS, MICRO_GAP_MS,
)
from twobyteasr.recognition.pipeline_environment import (
    RUNTIME_SETTINGS, RUNTIME_SETTINGS_PATH, RUNTIME_SETTINGS_WARNINGS, SCRIPT_DIR, PRIMARY_ASR_BACKEND,
    QWEN_ASR_BACKEND, QWEN_ASR_MODEL, QWEN_ASR_API_MODEL, QWEN_ASR_API_URL, FIRERED_ASR_BACKEND,
    LLM_MODEL, POLISH_LLM_BASE_URL_DEFAULT, GROUP_LLM_MODEL, GROUP_LLM_BASE_URL_DEFAULT,
    SHOW_SPEAKER_LABELS_IN_SRT, GLOSSARY_PATH, GAME_PROFILES_PATH, PROFILE_HISTORY_PATH,
    LEARNED_TERMS_PATH, HOST_VOICEPRINT_DIR, HOST_VOICEPRINT_REGISTRY_PATH, RUN_LOG_ROOT,
    FIRERED_SOURCE_DIR, _resolve_firered_model_dir, FIRERED_MODEL_DIR, PARALLEL_CLOUD_BATCHES,
    CLOUD_BATCH_WORKERS, PARALLEL_CPU_VAD, MOSS_PARALLEL_WORKERS, MOSS_PARALLEL_MIN_VRAM_GB,
    PARALLEL_GPU_ASR, PARALLEL_GPU_ASR_MIN_VRAM_GB, USE_FIRERED_BOUNDARY_REFINEMENT,
    USE_QWEN_ASR_REFERENCE, QWEN_ASR_BATCH_SIZE, CACHE_ROOT,
)
from twobyteasr.recognition.review_items import (
    _REVIEW_ITEM_LOCAL, _active_review_items, extend_review_items, capture_review_items,
    resolve_review_items, _REVIEW_SEVERITIES, _REVIEW_CATEGORY_SEVERITY, review_item_severity,
    add_review_item,
)
from twobyteasr.recognition.transcript_data import (
    serialize_segments, deserialize_segments, _CUE_RECEIPT_FIELDS, serialize_cues, deserialize_cues,
)


from twobyteasr.runtime_paths import pipeline_script_root


def _load_secret_value(*names):
    """Read a secret from process env first, then Windows DPAPI storage."""
    value, _ = read_secret_value(*names)
    return value


def require_runtime_secrets(require_dashscope=True, require_hf=False):
    missing = []
    if require_dashscope and not get_dashscope_api_key():
        missing.append("DASHSCOPE_API_KEY")
    if require_hf and not HF_TOKEN:
        missing.append("HF_TOKEN")
    if missing:
        local_secrets_path = secrets_path()
        raise RuntimeError(
            "缺少密钥："
            + ", ".join(missing)
            + "\n请任选一种方式配置后重开终端再运行：\n"
            + "1) 用户/系统环境变量 DASHSCOPE_API_KEY、HF_TOKEN\n"
            + f"2) 在程序的 AI 模型与密钥页面保存（加密文件：{local_secrets_path}）\n"
            + "PowerShell 当前会话示例：\n"
            + "  $env:DASHSCOPE_API_KEY = \"<your-dashscope-key>\"\n"
            + "  $env:HF_TOKEN = \"<your-hf-token>\""
        )


DASHSCOPE_API_KEY = _load_secret_value("DASHSCOPE_API_KEY", "2BYTEASR_DASHSCOPE_API_KEY")
HF_TOKEN = _load_secret_value("HF_TOKEN", "HUGGINGFACE_HUB_TOKEN", "2BYTEASR_HF_TOKEN")


from twobyteasr.glossary.term_constants import GAME_LEXICON_MAX_PROMPT_TERMS
from twobyteasr.glossary.glossary_input import clean_glossary_term


# 每次启动都默认通用模式，防止上一个游戏的词表污染下一期素材。
# 只有用户在运行时窗口里明确填写游戏并勾选术语增强，才会联网找词或套用游戏规则。
_DEFAULT_RUNTIME_CONTEXT = get_runtime_context()
_DEFAULT_RUNTIME_CONTEXT.output_review_track = bool(
    RUNTIME_SETTINGS["switches"]["output_review_track"]
)
_DEFAULT_RUNTIME_CONTEXT.force_refresh_polish_cache = bool(
    RUNTIME_SETTINGS["cache"]["force_refresh_polish"]
)
_DEFAULT_RUNTIME_CONTEXT.force_refresh_group_cache = bool(
    RUNTIME_SETTINGS["cache"]["force_refresh_group"]
)
_DEFAULT_RUNTIME_CONTEXT.dialogue_coverage_mode = str(
    RUNTIME_SETTINGS["switches"].get("dialogue_coverage_mode", "all_dialogue")
)

RUNTIME_GAME_NAME = _DEFAULT_RUNTIME_CONTEXT.game_name


RUNTIME_ENABLE_DOMAIN_TERMS = _DEFAULT_RUNTIME_CONTEXT.enable_domain_terms


RUNTIME_DISCOVERED_TERMS = _DEFAULT_RUNTIME_CONTEXT.discovered_terms


RUNTIME_OUTPUT_REVIEW_TRACK = _DEFAULT_RUNTIME_CONTEXT.output_review_track


RUNTIME_FORCE_REFRESH_API_CACHE = _DEFAULT_RUNTIME_CONTEXT.force_refresh_api_cache


# 校对和断句分别刷新，避免只想重跑其中一步时把两轮 DashScope 都作废。
RUNTIME_FORCE_REFRESH_POLISH_CACHE = _DEFAULT_RUNTIME_CONTEXT.force_refresh_polish_cache


RUNTIME_FORCE_REFRESH_GROUP_CACHE = _DEFAULT_RUNTIME_CONTEXT.force_refresh_group_cache


def _supplement_tool_path():
    """winget 等安装的 FFmpeg/ffprobe 可能不在当前进程 PATH（新装环境常见），
    把常见安装位置补充进 PATH，避免“缺少 ffmpeg/ffprobe”误报。
    便携包内置工具（tools/）也在此补齐：setup 只改安装进程的 PATH，
    从桌面启动的应用不会继承，运行前必须自愈。"""
    project_root = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "FFmpeg", "bin"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages"),
        os.path.join(os.environ.get("ProgramFiles", ""), "FFmpeg", "bin"),
        r"C:\ffmpeg\bin",
        # 便携包内置工具
        os.path.join(project_root, "tools", "ffmpeg", "bin"),
        os.path.join(project_root, "tools"),
        os.path.join(project_root, "tools", "git", "cmd"),
        os.path.join(project_root, "tools", "git", "bin"),
    ]
    extra = [c for c in candidates if c and os.path.isdir(c)]
    for base in candidates:
        if not base or not os.path.isdir(base):
            continue
        if os.path.basename(base) == "Packages":
            # winget portable 包实际解压在 WinGet\Packages\<包名>\...，递归定位 ffmpeg.exe。
            # 限制扫描深度：未安装 ffmpeg 的机器上不应遍历整棵 WinGet 目录树。
            for root, dirs, files in os.walk(base):
                if "ffmpeg.exe" in files:
                    extra.append(root)
                    dirs[:] = []
                    continue
                depth = root[len(base):].count(os.sep)
                if depth >= 3:
                    dirs[:] = []
    if extra:
        os.environ["PATH"] = os.pathsep.join(
            [*dict.fromkeys(extra), os.environ.get("PATH", "")]
        )


_supplement_tool_path()


RUNTIME_EXPECTED_SPEAKERS = _DEFAULT_RUNTIME_CONTEXT.expected_speakers
RUNTIME_DIALOGUE_COVERAGE_MODE = _DEFAULT_RUNTIME_CONTEXT.dialogue_coverage_mode


RUNTIME_CANCELLATION_TOKEN = _DEFAULT_RUNTIME_CONTEXT.cancellation_token


RUN_EVENT_LOG_PATH = _DEFAULT_RUNTIME_CONTEXT.event_log_path


from twobyteasr.glossary.catalog_metadata import BUILTIN_GAME_PROFILES


def get_dashscope_api_key():
    """Always resolve the latest key (environment wins over DPAPI storage)."""
    return _load_secret_value(
        "DASHSCOPE_API_KEY",
        "2BYTEASR_DASHSCOPE_API_KEY",
        "GROUP_LLM_API_KEY",
    )


def polish_llm_settings():
    """Return the current OpenAI-compatible endpoint used by subtitle correction."""
    snapshot = get_runtime_context().provider_snapshot
    if snapshot is not None:
        return snapshot.endpoint()
    return endpoint_from_settings(RUNTIME_SETTINGS, "polish")


def describe_secret_source(value_name="DASHSCOPE_API_KEY"):
    """Return a safe debug string describing which source provided the API key.

    只返回来源描述，绝不返回密钥本身；需要明文请直接读环境变量或
    ``read_secret_value``（调用方负责掩码）。
    """
    for name in ("DASHSCOPE_API_KEY", "2BYTEASR_DASHSCOPE_API_KEY", "GROUP_LLM_API_KEY"):
        raw = str(os.environ.get(name, "") or "").strip()
        if raw:
            return f"env:{name}"
    names = ("DASHSCOPE_API_KEY", "2BYTEASR_DASHSCOPE_API_KEY", "GROUP_LLM_API_KEY")
    raw, source = read_secret_value(*names)
    if raw:
        name = source.rsplit("/", 1)[-1].strip()
        return f"dpapi:{name}"
    return "missing"


def mask_api_key(key):
    key = str(key or "")
    if not key:
        return "<empty>"
    if len(key) <= 12:
        return key[:3] + "..."
    return f"{key[:8]}...{key[-4:]} (len={len(key)})"


def group_llm_settings():
    """Return the current OpenAI-compatible endpoint used by full-text grouping."""
    snapshot = get_runtime_context().provider_snapshot
    if snapshot is not None:
        return snapshot.endpoint()
    return endpoint_from_settings(RUNTIME_SETTINGS, "group")


def adopt_profile_runtime_settings(settings, warnings=()):
    """Publish an already persisted complete profile to legacy task globals."""
    global RUNTIME_SETTINGS, RUNTIME_SETTINGS_WARNINGS
    RUNTIME_SETTINGS = settings
    RUNTIME_SETTINGS_WARNINGS = list(warnings)
    names = {
        'PRIMARY_ASR_BACKEND': 'primary_asr_backend', 'QWEN_ASR_BACKEND': 'qwen_asr_backend',
        'QWEN_ASR_MODEL': 'qwen_asr_model', 'QWEN_ASR_API_MODEL': 'qwen_asr_api_model',
        'QWEN_ASR_API_URL': 'qwen_asr_api_url', 'FIRERED_ASR_BACKEND': 'firered_asr_backend',
        'LLM_MODEL': 'polish_model', 'POLISH_LLM_BASE_URL_DEFAULT': 'polish_base_url',
        'GROUP_LLM_MODEL': 'group_model', 'GROUP_LLM_BASE_URL_DEFAULT': 'group_base_url',
    }
    for name, key in names.items():
        globals()[name] = settings['models'][key]
    globals()['USE_QWEN_ASR_REFERENCE'] = settings['models']['qwen_asr_backend'] != 'off'
    globals()['USE_FIRERED_BOUNDARY_REFINEMENT'] = settings['models']['firered_asr_backend'] != 'off'


def configure_runtime_llms(
    models,
    *,
    polish_key="",
    group_key="",
    share_key=False,
    unified_glm_processing=None,
    use_ai_grouping=None,
    enable_ai_polish=None,
    prefer_arabic_numbers=None,
    ai_polish_doubtful_only=None,
):
    """Apply UI-selected model settings and persist only explicitly entered keys."""
    global RUNTIME_SETTINGS, RUNTIME_SETTINGS_WARNINGS, LLM_MODEL, POLISH_LLM_BASE_URL_DEFAULT
    global GROUP_LLM_MODEL, GROUP_LLM_BASE_URL_DEFAULT, DASHSCOPE_API_KEY

    updated = json.loads(json.dumps(RUNTIME_SETTINGS, ensure_ascii=False))
    for key in (
        "polish_transport",
        "polish_protocol",
        "polish_provider",
        "polish_model",
        "polish_base_url",
        "group_transport",
        "group_protocol",
        "group_provider",
        "group_model",
        "group_base_url",
        "ai_service",
    ):
        value = str(models.get(key, "") or "").strip()
        if value or key.endswith("_model") and str(models.get(key[:-5] + "transport") or "").endswith("_cli"):
            updated["models"][key] = value
    for key in ("ai_design_vision_mode", "ai_design_vision_service", "ai_design_vision_model"):
        if key in models:
            updated["models"][key] = str(models[key] or "").strip()
    reasoning_profiles = models.get("reasoning_profiles")
    if isinstance(reasoning_profiles, dict):
        updated["models"].setdefault("reasoning_profiles", {}).update(reasoning_profiles)
    profiles = models.get("provider_profiles")
    for stage in ('polish', 'group'):
        for option in ('json_mode', 'structured_output', 'stream'):
            key = stage+'_'+option
            if isinstance(models.get(key), bool):
                updated['models'][key] = models[key]
    if isinstance(profiles, dict) and profiles:
        updated["models"]["provider_profiles"] = json.loads(
            json.dumps(profiles, ensure_ascii=False)
        )
    if unified_glm_processing is not None:
        updated["switches"]["unified_glm_processing"] = bool(
            unified_glm_processing
        )
    if use_ai_grouping is not None:
        updated["switches"]["use_ai_grouping"] = bool(use_ai_grouping)
    if enable_ai_polish is not None:
        updated["switches"]["enable_ai_polish"] = bool(enable_ai_polish)
    if prefer_arabic_numbers is not None:
        updated['switches']['prefer_arabic_numbers'] = bool(prefer_arabic_numbers)
    if ai_polish_doubtful_only is not None:
        updated['switches']['ai_polish_doubtful_only'] = bool(ai_polish_doubtful_only)
    # 显式 project_root 只用于源码树；打包模式下让 settings 层自己解析稳定
    # 配置根（%LOCALAPPDATA%\2ByteASR），避免每次构建重置用户 Provider 配置。
    if polish_key or group_key:
        save_api_keys(
            polish_key=polish_key,
            group_key=group_key,
            share_key=bool(share_key),
        )
    saved, _, warnings = save_runtime_settings(updated)
    # Publish only after synchronous credential and settings writes succeed.
    # Profile application and AI Save share the same legacy-global update.
    adopt_profile_runtime_settings(saved, warnings)
    DASHSCOPE_API_KEY = get_dashscope_api_key()
    return warnings


def configure_runtime_asr(
    models,
    *,
    qwen_asr_key="",
):
    """Persist ASR backend choices and an optional DPAPI-protected Qwen key."""
    global RUNTIME_SETTINGS, RUNTIME_SETTINGS_WARNINGS
    global PRIMARY_ASR_BACKEND, QWEN_ASR_BACKEND, QWEN_ASR_MODEL, QWEN_ASR_API_MODEL, QWEN_ASR_API_URL
    global FIRERED_ASR_BACKEND, USE_QWEN_ASR_REFERENCE, USE_FIRERED_BOUNDARY_REFINEMENT

    updated = json.loads(json.dumps(RUNTIME_SETTINGS, ensure_ascii=False))
    for key in (
        "primary_asr_backend",
        "qwen_asr_backend",
        "qwen_asr_model",
        "qwen_asr_api_provider",
        "qwen_asr_api_protocol",
        "qwen_asr_api_model",
        "qwen_asr_api_url",
        "firered_asr_backend",
        "api_transcribe_style",
        "speaker_source",
    ):
        value = str(models.get(key, "") or "").strip()
        if value:
            updated["models"][key] = value
    # 四十轮：OSS 临时中转（非密钥字段；类型口径与 settings._merge_known_settings 一致）。
    for key in ("oss_region", "oss_endpoint", "oss_bucket", "oss_prefix"):
        value = str(models.get(key, "") or "").strip()
        if value:
            updated["models"][key] = value
    for option in ("scribe_secondary", "scribe_numbers", "seed_standard_context", "seed_standard_app_id",
                   "fun_flash_context", "qwen_audio_4_context", "qwen_audio_4_scene"):
        if option in models:
            updated["models"][option] = str(models[option] or "").strip()
    if "oss_signed_url_ttl" in models:
        try:
            updated["models"]["oss_signed_url_ttl"] = min(
                604800, max(300, int(models["oss_signed_url_ttl"]))
            )
        except (TypeError, ValueError):
            pass
    if isinstance(models.get("oss_auto_delete"), bool):
        updated["models"]["oss_auto_delete"] = models["oss_auto_delete"]
    updated["switches"]["enable_qwen_asr_reference"] = (
        updated["models"]["qwen_asr_backend"] != "off"
    )
    updated["switches"]["enable_firered_boundary_refinement"] = (
        updated["models"]["firered_asr_backend"] != "off"
    )
    RUNTIME_SETTINGS, _, warnings = save_runtime_settings(updated)
    RUNTIME_SETTINGS_WARNINGS = list(warnings)
    # Legacy bucket write for qwen_asr_key is intentionally skipped.
    # Modern ASR saves use provider+base scoped DPAPI keys via save_api_key_for.
    # This enforces "key belongs to Provider/Endpoint, not a global ASR key".
    # Old installs that only have the legacy name are still read via fallback in read_api_key.
    # if qwen_asr_key:
    #     save_api_keys(qwen_asr_key=qwen_asr_key)

    PRIMARY_ASR_BACKEND = RUNTIME_SETTINGS["models"].get("primary_asr_backend", "moss")
    QWEN_ASR_BACKEND = RUNTIME_SETTINGS["models"]["qwen_asr_backend"]
    QWEN_ASR_MODEL = RUNTIME_SETTINGS["models"]["qwen_asr_model"]
    QWEN_ASR_API_MODEL = RUNTIME_SETTINGS["models"]["qwen_asr_api_model"]
    QWEN_ASR_API_URL = RUNTIME_SETTINGS["models"]["qwen_asr_api_url"]
    FIRERED_ASR_BACKEND = RUNTIME_SETTINGS["models"]["firered_asr_backend"]
    USE_QWEN_ASR_REFERENCE = QWEN_ASR_BACKEND != "off"
    USE_FIRERED_BOUNDARY_REFINEMENT = FIRERED_ASR_BACKEND != "off"
    return warnings


from twobyteasr.providers.llm_adapter import (
    LLMRequestError,
    classify_structured_output_failure,
    extract_chat_message_text,
    get_last_llm_response_diagnostics,
    llm_provider_capabilities,
    llm_response_preview,
    post_chat_completion,
    record_structured_output_failure,
    run_llm_json_self_test,
)
def boundaries_to_segmented_text(source_text, boundary_offsets):
    text = clean_subtitle_text(source_text)
    total = display_length(text)
    ordered = sorted({int(x) for x in boundary_offsets if int(x) > 0})
    if not ordered or ordered[-1] != total:
        # repair last
        ordered = [offset for offset in ordered if 0 < offset < total] + [total]
    start = 0
    parts = []
    for offset in ordered:
        parts.append(text[start:offset])
        start = offset
    if any(part == "" for part in parts):
        raise ValueError("空分段")
    return "|".join(parts)


def validate_grouping_boundaries_with_llm(
    segment_batch,
    boundary_offsets,
    firered_tokens=(),
    provider_snapshot=None,
    batch_diagnostics=None,
    retry_budget=None,
):
    """第二轮云端校验：只允许移动竖线，禁止增删改任何原字。"""
    source_text = "".join(segment.text for segment in segment_batch)
    total_length = display_length(source_text)
    if total_length <= 1 or len(boundary_offsets) <= 1:
        return list(boundary_offsets)

    try:
        segmented_text = boundaries_to_segmented_text(source_text, boundary_offsets)
    except Exception:
        return list(boundary_offsets)

    from twobyteasr.providers.asr_provider_snapshot import task_provider_snapshot, request_record, classify_request_error
    snapshot = provider_snapshot or task_provider_snapshot("group")
    if retry_budget is not None and not retry_budget.take():
        record_run_event("grouping_validate_skip", error="shared_retry_budget_exhausted",
                         provider_snapshot_fingerprint=snapshot.fingerprint)
        return list(boundary_offsets)
    settings = snapshot.endpoint()
    diag = request_record(snapshot, stage="grouped_validate",
        batch_id=(batch_diagnostics or {}).get("batch_id"), speaker=segment_batch[0].speaker,
        attempt=1, cache_key=(batch_diagnostics or {}).get("cache_key", ""), input_characters=len(source_text))
    started = time.perf_counter()
    prompt = f"""你是中文口语视频字幕的断句校验器，不是润色器、不是校对器。

绝对约束：
1. 只能移动竖线“|”的位置；不能修改、增删、替换、重排 source_text 的任何字符。
2. 返回的 segmented_text 去掉全部“|”后，必须与 source_text 逐字完全一致。
3. 若竖线切开了完整词/短语（例如“估|计”“眼|皮”“接|受”“能|力”“为什|么”“商|城”“其实我的|…”“我的眼|皮”），必须把竖线挪到该结构之前或之后，使左右都是可独立听懂的口语成分。
4. pause 气口很重要；但若 pause 落在完整词或未完成成分内部，不能保留错误切开。
5. 目标中位数约 {PREFERRED_MAX_SUBTITLE_CHARS} 字，常规不超过 {MAX_SUBTITLE_CHARS} 字；完整短语可到 {COMPLETE_PHRASE_SOFT_MAX_CHARS} 字。不要为了变短而过切，也不要留下短残尾。
6. 只修明显坏切：词中切开、上条停在“的/一个/这个”且下条是短中心语（如“300万的｜启动资金啊”“进入一个｜珊瑚场啊”）、1-3 字残句。合格则原样返回；单字条并入邻句或消竖线。
7. 已合格则原样返回。
8. 只返回 JSON：{{"segmented_text":"第一条|第二条","boundaries":[8,17,{total_length}]}}。boundaries 严格递增且最后一项等于 {total_length}。"""

    request_body = {
        "source_text": source_text,
        "total_length": total_length,
        "segmented_text": segmented_text,
        "boundaries": list(boundary_offsets),
    }
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(request_body, ensure_ascii=False)},
    ]
    from twobyteasr.providers.asr_provider_snapshot import task_provider_snapshot
    try:
        from twobyteasr.providers.ai_providers import provider_for_stage
        content = provider_for_stage(snapshot.execution_settings(), "group", sender=post_chat_completion).complete(
            messages, stage="grouped_validate", operation_kind='group', max_tokens=snapshot.max_output_tokens,
            temperature=0.0, timeout=snapshot.timeout_policy.total, _timeout_policy=snapshot.timeout_policy,
            request_diagnostics=diag, enable_thinking=snapshot.enable_thinking,
            thinking_protocol=snapshot.thinking_protocol, response_format={"type": "json_object"},
            cancel_check=lambda: bool(getattr(get_runtime_context().cancellation_token, "is_cancelled", False)),
        )
        diag["raw_response_length"] = len(content)
        from twobyteasr.subtitle_rules.grouping_contract import parse_grouping_response
        new_boundaries, _returned = parse_grouping_response(content, source_text)
        texts_from_boundary_offsets(segment_batch, new_boundaries, firered_tokens)
        return new_boundaries
    except Exception as exc:
        print(f"   [警告] 断句校验未采纳，沿用首轮边界：{exc}")
        diag["fallback_reason"] = classify_request_error(exc)
        record_run_event("grouping_validate_skip", error=classify_request_error(exc),
                         provider_snapshot_fingerprint=snapshot.fingerprint)
        if classify_request_error(exc) == "cancelled":
            from twobyteasr.recognition.service import CancelledError
            raise CancelledError("断句任务已取消。") from exc
    finally:
        diag["total_duration_ms"] = round((time.perf_counter()-started)*1000, 3)
        diag["validator_result"] = "accepted_boundary_check" if diag["fallback_reason"] is None else "kept_first_pass"
        record_run_event("asr_provider_request", **diag)
    return list(boundary_offsets)


from twobyteasr.glossary.catalog_metadata import runtime_game_identity, canonicalize_runtime_game_name


_GAME_PROFILES_CACHE = {"mtime_ns": 0, "profiles": {}}


def load_game_profiles():
    """读取并缓存 35KB 的游戏配置；文件变化时自动失效（进程内缓存）。"""
    try:
        stat = os.stat(GAME_PROFILES_PATH)
        mtime_ns = stat.st_mtime_ns
    except OSError:
        return {}
    if _GAME_PROFILES_CACHE["mtime_ns"] == mtime_ns:
        return _GAME_PROFILES_CACHE["profiles"]
    try:
        with open(GAME_PROFILES_PATH, "r", encoding="utf-8-sig") as file:
            payload = json.load(file)
        profiles = payload.get("profiles", {})
        profiles = profiles if isinstance(profiles, dict) else {}
    except (OSError, ValueError, TypeError):
        profiles = {}
    _GAME_PROFILES_CACHE["mtime_ns"] = mtime_ns
    _GAME_PROFILES_CACHE["profiles"] = profiles
    return profiles


def active_game_profile():
    snapshot = getattr(get_runtime_context(), "glossary_snapshot", None)
    if snapshot is not None:
        # Runtime reads pinned profile data, even after a page renames/edits it.
        identity = runtime_game_identity(get_runtime_context().game_name)
        for library in snapshot.libraries:
            if runtime_game_identity(library.name) == identity and library.profile_json:
                return json.loads(library.profile_json)
        return {}
    identity = runtime_game_identity(RUNTIME_GAME_NAME)
    for name, profile in load_game_profiles().items():
        if runtime_game_identity(profile.get("identity", name)) == identity:
            return profile
    return {}


def active_profile_term_items():
    items = active_game_profile().get("terms", [])
    return [item for item in items if isinstance(item, dict) and item.get("canonical")]


def active_profile_terms():
    return list(
        dict.fromkeys(
            clean_subtitle_text(item["canonical"])
            for item in active_profile_term_items()
            if clean_subtitle_text(item["canonical"])
        )
    )


def active_profile_alias_rules():
    """把专名别名分成安全全文替换和需要独立 ASR 支持的短词。"""
    rules = []
    for item in active_profile_term_items():
        target = clean_subtitle_text(item.get("canonical", ""))
        explicit_mode = str(item.get("replacement_mode", "")).strip().lower()
        for source in item.get("aliases", []):
            source = clean_subtitle_text(source)
            if not source or not target or source == target:
                continue
            if explicit_mode in ("global", "contextual"):
                mode = explicit_mode
            else:
                # 三字以上错词通常足够独特；二字日常词（落地、封印、码头等）
                # 必须得到另一套 ASR 的正确专名支持，防止 PVP 词表污染普通对话。
                mode = "global" if display_length(source) >= 3 else "contextual"
            rules.append(
                {
                    "source": source,
                    "target": target,
                    "mode": mode,
                    "category": str(item.get("category", "game_term")),
                }
            )
    return rules


def active_blocked_mapping_pairs():
    result = set()
    for item in active_game_profile().get("blocked_mappings", []):
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        source = content_only(item[0])
        target = content_only(item[1])
        if source and target:
            result.add((source, target))
    return result


def _profile_lexicon_paths_for(profile):
    from twobyteasr.glossary.catalog_metadata import profile_lexicon_paths
    return profile_lexicon_paths(profile, SCRIPT_DIR)


def active_profile_lexicon_paths():
    """当前内容 profile 的词库路径（浏览/单库语义）。"""
    return _profile_lexicon_paths_for(active_game_profile())


def _iter_enabled_profiles():
    """按本批启用词库顺序产出 (profile) ；找不到匹配的 id 跳过。"""
    snapshot = getattr(get_runtime_context(), "glossary_snapshot", None)
    if snapshot is not None:
        for library in snapshot.libraries:
            profile = json.loads(library.profile_json) if library.profile_json else {}
            if profile:
                yield profile
        return
    profiles = load_game_profiles()
    for identity in runtime_enabled_glossary_ids():
        for name, profile in profiles.items():
            if runtime_game_identity(str(profile.get("identity", name))) == identity:
                yield profile
                break


def enabled_profile_lexicon_paths():
    """本批启用词库的全部词库路径（pipeline 多词库语义）。"""
    paths = []
    for profile in _iter_enabled_profiles():
        paths.extend(_profile_lexicon_paths_for(profile))
    return list(dict.fromkeys(paths))


def load_enabled_game_lexicon_names():
    """读取本批启用词库的全部本地图鉴（弱候选，不直接触发替换）。"""
    snapshot = getattr(get_runtime_context(), "glossary_snapshot", None)
    if snapshot is not None:
        return list(dict.fromkeys(x for library in snapshot.libraries for x in library.reference_terms)), [
            (library.name, len(library.reference_terms), len(library.reference_terms))
            for library in snapshot.libraries if library.reference_terms]
    names = []
    loaded = []
    for path in enabled_profile_lexicon_paths():
        try:
            with open(path, "r", encoding="utf-8-sig") as file:
                payload = json.load(file)
            entries = payload.get("entries", [])
            current = [
                clean_subtitle_text(item.get("name", ""))
                for item in entries
                if isinstance(item, dict) and clean_subtitle_text(item.get("name", ""))
            ]
            names.extend(current)
            loaded.append(
                (
                    payload.get("category", os.path.basename(path)),
                    len(entries),
                    len(set(current)),
                )
            )
        except (OSError, ValueError, TypeError):
            continue
    return list(dict.fromkeys(names)), loaded


def load_active_game_lexicon_names(include_hidden: bool = False):
    """读取当前内容 profile 的完整本地图鉴（浏览/单库语义）。

    用户明确隐藏的参考词默认不返回（弱候选/统计都不再包含），
    术语库管理界面用 include_hidden=True 列出"已隐藏"行以便恢复。
    """
    from twobyteasr.glossary.catalog_metadata import lexicon_names
    hidden = set() if include_hidden else hidden_reference_terms_for_game(RUNTIME_GAME_NAME)
    return lexicon_names(active_profile_lexicon_paths(), RUNTIME_GAME_NAME, hidden)


def active_game_lexicon_signature():
    return {
        os.path.relpath(path, SCRIPT_DIR).replace("\\", "/"): file_digest(path)
        for path in active_profile_lexicon_paths()
    }


def enabled_game_lexicon_signature():
    return {
        os.path.relpath(path, SCRIPT_DIR).replace("\\", "/"): file_digest(path)
        for path in enabled_profile_lexicon_paths()
    }


def _glossary_write_locked(callback):
    from functools import wraps
    @wraps(callback)
    def write(*args, **kwargs):
        from twobyteasr.glossary.learning_review import storage_lock
        from twobyteasr.storage.guarded_publish import protect
        with storage_lock(LEARNED_TERMS_PATH), protect(LEARNED_TERMS_PATH):
            return callback(*args, **kwargs)
    return write


def load_learned_term_payload(*, strict=False):
    """The user's own glossary. Every writer passes ``strict=True``: it raises when the file cannot
    be read, so that nothing is saved over words nobody has seen. A reader gets the spare copy of a
    damaged file, which also repairs it (``storage/kept_copy``), or an empty glossary without one.
    """
    empty = {"schema": 1, "games": {}}
    if not strict:
        from twobyteasr.storage import kept_copy
        try:
            payload = kept_copy.load(LEARNED_TERMS_PATH)
        except (OSError, ValueError, TypeError):
            return empty
        return empty if payload is None else payload
    try:
        with open(LEARNED_TERMS_PATH, "r", encoding="utf-8-sig") as file:
            payload = json.load(file)
    except FileNotFoundError:
        from twobyteasr.storage import kept_copy
        payload = kept_copy.load(LEARNED_TERMS_PATH)        # gone, but not its spare copy: put back first
        if payload is None:
            return empty
        raise OSError("词库文件刚才不见了，已从备份放回；请再保存一次")
    if not isinstance(payload, dict):
        raise ValueError("词库文件格式无效，未写入")
    return payload


_LEARNED_PAYLOAD_VIEW = {"key": None, "payload": None}
_FILE_PAYLOAD_LOADER = load_learned_term_payload


def _learned_term_payload_view():
    """Parsed learned-term file for read-only callers; never mutate the result.

    The file is ~0.5 MB and the home page alone asked for it ~70 times at
    startup. Writers keep using ``load_learned_term_payload`` (a fresh copy);
    any write replaces the file, which changes the (mtime, size) key.
    """
    loader = load_learned_term_payload
    if loader is not _FILE_PAYLOAD_LOADER:  # a replaced loader is not keyed by the file
        return loader()
    path = LEARNED_TERMS_PATH
    from twobyteasr.glossary.query_index import file_identity
    stamp = file_identity(path)
    if stamp is None:
        return {"schema": 1, "games": {}}
    key = (str(path), stamp)
    cached = _LEARNED_PAYLOAD_VIEW
    if cached["key"] != key:
        payload = load_learned_term_payload()
        cached["payload"], cached["key"] = payload, key
        return payload
    return cached["payload"]


def _glossary_entry_key(value, games):
    from twobyteasr.glossary.catalog_metadata import entry_key
    return entry_key(value, games)


def _glossary_write_key(value, games):
    key = _glossary_entry_key(value, games)
    if key:
        return key
    matches = [entry for entry in games.values() if isinstance(entry, dict)
               and runtime_game_identity(entry.get('game', '')) == runtime_game_identity(value)]
    if len(matches) > 1:
        raise ValueError('同名词库存在多个稳定 ID，请明确选择目标词库后再保存。')
    return runtime_game_identity(value)


def glossary_catalog():
    """Small metadata catalog, shared by Home, the library page and tasks.

    Legacy dict keys are retained as stable IDs. Reading never migrates or guesses
    historical spellings. Renaming changes only the display name.
    """
    from twobyteasr.glossary.catalog_metadata import catalog_rows
    return catalog_rows(load_game_profiles(), _learned_term_payload_view().get("games", {}), hidden_runtime_game_profile_ids())


def resolve_glossary_identity(value):
    from twobyteasr.glossary.catalog_metadata import resolve_identity
    return resolve_identity(value, glossary_catalog()) if value else ""


def glossary_display_name(value):
    identity = resolve_glossary_identity(value)
    return next((row["name"] for row in glossary_catalog() if row["id"] == identity), str(value or ""))


def _touch_glossary_entry(entry, key):
    entry["library_id"] = str(entry.get("library_id", key))
    entry["revision"] = int(entry.get("revision", 0) or 0) + 1


@_glossary_write_locked
def create_learned_content(game_name, content_type="game", *, create_new=False):
    name = canonicalize_runtime_game_name(game_name)
    if not name:
        return ""
    payload = load_learned_term_payload(strict=True)
    games = payload.setdefault("games", {})
    identity = _glossary_entry_key(game_name, games)
    if not identity and not create_new:
        identity = _glossary_write_key(game_name, games)
        if identity not in games:
            identity = ''
    if not identity or create_new:
        identity = ("library:" + uuid.uuid4().hex) if create_new else runtime_game_identity(name)
        if identity in games:
            identity = "library:" + uuid.uuid4().hex
        games[identity] = {"game": name, "mappings": []}
    entry = games[identity]
    entry["content_type"] = str(content_type) if content_type in {"game", "event", "series", "creator", "other"} else "other"
    _touch_glossary_entry(entry, identity)
    payload["schema"] = max(2, int(payload.get("schema", 1) or 1))
    payload["hidden_profile_ids"] = [key for key in payload.get("hidden_profile_ids", []) if key != identity]
    os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
    atomic_write_json(LEARNED_TERMS_PATH, payload)
    return entry["library_id"]


@_glossary_write_locked
def rename_learned_content(library_id, new_name):
    name = canonicalize_runtime_game_name(new_name)
    payload = load_learned_term_payload(strict=True)
    games = payload.get("games", {})
    identity = _glossary_entry_key(library_id, games)
    if not identity or not name:
        return False
    games[identity]["game"] = name
    _touch_glossary_entry(games[identity], identity)
    atomic_write_json(LEARNED_TERMS_PATH, payload)
    return True


def learned_content_note(library_id):
    """The user's note to AI for one library ('' when none). 2026-10-16, ADR 0124."""
    games = _learned_term_payload_view().get("games", {})
    identity = _glossary_entry_key(library_id, games)
    return str((games.get(identity) or {}).get("ai_note") or "") if identity else ""


@_glossary_write_locked
def set_learned_content_note(game_name, library_id, note):
    """Save (or clear) the note sent to AI with this library; a built-in library
    without a personal entry gets one holding only its name and the note."""
    from twobyteasr.glossary.terminology import AI_NOTE_LIMIT
    note = str(note or "").replace("\r\n", "\n").strip()[:AI_NOTE_LIMIT]
    payload = load_learned_term_payload(strict=True)
    games = payload.setdefault("games", {})
    identity = _glossary_entry_key(library_id, games) or _glossary_entry_key(game_name, games)
    if not identity:
        if not note:
            return True
        identity = _glossary_write_key(library_id or game_name, games)
        if not identity:
            return False
        payload["schema"] = max(2, int(payload.get("schema", 1) or 1))
        games[identity] = {"game": canonicalize_runtime_game_name(game_name) or identity,
                           "library_id": str(library_id or identity), "mappings": []}
    entry = games[identity]
    if note == str(entry.get("ai_note") or ""):
        return True
    if note:
        entry["ai_note"] = note
    else:
        entry.pop("ai_note", None)
    _touch_glossary_entry(entry, identity)
    atomic_write_json(LEARNED_TERMS_PATH, payload)
    return True


TERM_PROVENANCE_BUILTIN = "builtin"
TERM_PROVENANCE_OFFICIAL = "official"
TERM_PROVENANCE_USER_CONFIRMED = "user_confirmed"
TERM_PROVENANCE_LEARNED = "learned"
TERM_PROVENANCE_CANDIDATE = "candidate"
_TERM_PROVENANCES = {
    TERM_PROVENANCE_BUILTIN,
    TERM_PROVENANCE_OFFICIAL,
    TERM_PROVENANCE_USER_CONFIRMED,
    TERM_PROVENANCE_LEARNED,
    TERM_PROVENANCE_CANDIDATE,
}


def learned_mapping_provenance(mapping):
    from twobyteasr.glossary.catalog_metadata import mapping_provenance
    return mapping_provenance(mapping)


def _normalized_learned_mapping(mapping):
    result = dict(mapping)
    result["provenance"] = learned_mapping_provenance(result)
    from twobyteasr.glossary.terminology import mapping_is_confirmed
    result["confirmed"] = mapping_is_confirmed(result,
        inferred_manual=result["provenance"] == TERM_PROVENANCE_USER_CONFIRMED)
    return result


def builtin_reference_terms_for_game(game_name, include_hidden: bool = False):
    from twobyteasr.glossary.catalog_metadata import profile_of, profile_reference_names
    hidden = set() if include_hidden else hidden_reference_terms_for_game(game_name)
    return profile_reference_names(profile_of(load_game_profiles(), game_name), hidden)


def _learned_payload_save(payload):
    try:
        os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
        atomic_write_json(LEARNED_TERMS_PATH, payload)
        return True
    except OSError:
        return False


def hidden_reference_terms_for_game(game_name):
    """User-hidden builtin reference words for one game (persistent exclusion).

    Later AI updates / builtin refreshes must never resurrect these.
    """
    identity = runtime_game_identity(canonicalize_runtime_game_name(game_name))
    if not identity:
        return set()
    from twobyteasr.glossary.catalog_metadata import hidden_references
    return hidden_references(_learned_term_payload_view().get("games", {}).get(identity))


@_glossary_write_locked
def set_reference_terms_hidden(game_name, names, hidden: bool) -> int:
    """Hide (or restore) builtin reference words for one game."""
    identity = runtime_game_identity(canonicalize_runtime_game_name(game_name))
    if not identity:
        return 0
    targets = {clean_subtitle_text(item) for item in names if clean_subtitle_text(item)}
    if not targets:
        return 0
    payload = load_learned_term_payload(strict=True)
    entry = payload.setdefault("games", {}).setdefault(
        identity, {"game": canonicalize_runtime_game_name(game_name), "mappings": []}
    )
    current = {
        clean_subtitle_text(item)
        for item in entry.get("hidden_reference_terms", [])
        if clean_subtitle_text(item)
    }
    changed = current.copy()
    if hidden:
        changed |= targets
    else:
        changed -= targets
    if changed == current:
        return 0
    entry["hidden_reference_terms"] = sorted(changed)
    return len(targets) if _learned_payload_save(payload) else 0


def hidden_runtime_game_profile_ids():
    payload = _learned_term_payload_view()
    return {
        str(item)
        for item in payload.get("hidden_profile_ids", [])
        if str(item).strip()
    }


def is_runtime_game_profile_hidden(game_name):
    return runtime_game_identity(canonicalize_runtime_game_name(game_name)) in hidden_runtime_game_profile_ids()


@_glossary_write_locked
def unhide_runtime_game_profile(game_name):
    """Show a deleted built-in library again (2026-10-25); its built-in content was never touched."""
    identity = runtime_game_identity(canonicalize_runtime_game_name(game_name))
    payload = load_learned_term_payload(strict=True)
    hidden = [str(item) for item in payload.get("hidden_profile_ids", []) if str(item).strip()]
    if not identity or identity not in hidden:
        return False
    payload["hidden_profile_ids"] = [item for item in hidden if item != identity]
    try:
        os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
        atomic_write_json(LEARNED_TERMS_PATH, payload)
    except OSError:
        return False
    return True


def hidden_runtime_game_profile_names():
    """Built-in libraries the user deleted, by display name (2026-10-25)."""
    hidden = hidden_runtime_game_profile_ids()
    return [str(name) for name, profile in load_game_profiles().items()
            if runtime_game_identity(profile.get("identity", name)) in hidden]


@_glossary_write_locked
def hide_runtime_game_profile(game_name):
    identity = runtime_game_identity(canonicalize_runtime_game_name(game_name))
    if not identity:
        return False
    payload = load_learned_term_payload(strict=True)
    hidden = [str(item) for item in payload.get("hidden_profile_ids", []) if str(item).strip()]
    if identity not in hidden:
        hidden.append(identity)
    payload["hidden_profile_ids"] = hidden
    try:
        os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
        atomic_write_json(LEARNED_TERMS_PATH, payload)
    except OSError:
        return False
    return True


@_glossary_write_locked
def migrate_user_verified_profile_terms():
    """Migrate only profile rows whose source explicitly proves user ownership."""
    from twobyteasr.glossary.catalog_metadata import unmoved_user_rows, user_confirmed_term
    payload = load_learned_term_payload(strict=True)
    payload["schema"] = max(2, int(payload.get("schema", 1) or 1))
    games = payload.setdefault("games", {})
    added = 0
    changed = False
    for game_name, profile in load_game_profiles().items():
        identity = runtime_game_identity(str(profile.get("identity", game_name)))
        if not identity or not any(map(user_confirmed_term, profile.get("terms", []))):
            continue
        entry = games.setdefault(identity, {"game": game_name, "mappings": []})
        entry.setdefault("game", game_name)
        rows = unmoved_user_rows(profile, entry.get("mappings", ()))
        if rows:
            entry.setdefault("mappings", []).extend(rows)
            added += len(rows)
            changed = True
    if changed:
        for entry in games.values():
            if isinstance(entry, dict):
                entry["mappings"] = sorted(
                    entry.get("mappings", []),
                    key=lambda item: (str(item.get("to", "")), str(item.get("from", ""))),
                )
        try:
            os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
            atomic_write_json(LEARNED_TERMS_PATH, payload)
        except OSError as exc:
            print(f"   [警告] 旧版用户术语迁移未能保存：{exc}")
            return 0
    return added


def runtime_enabled_glossary_ids():
    """本批启用的词库 identity 列表（多词库）。

    空时回退到当前内容（旧单库行为）。从 active RuntimeContext 读取，
    不在 stage 模块（polishing 等）里直接写 RUNTIME_GAME_NAME。
    """
    from twobyteasr.recognition.run_context import get_runtime_context

    context = get_runtime_context()
    if not bool(getattr(context, "enable_domain_terms", False)):
        return []
    ids = [
        str(item)
        for item in getattr(context, "enabled_glossary_ids", ()) or ()
        if str(item).strip()
    ]
    if not ids:
        name = str(getattr(context, "game_name", "") or "") or RUNTIME_GAME_NAME
        if name:
            ids = [runtime_game_identity(name)]
    return list(dict.fromkeys(ids))


def learned_mappings_for_game(game_name=None):
    """已确认/学习映射。game_name 显式传参时只看该库（浏览语义）；
    不传时按本批启用的词库集合合并（pipeline 语义）。"""
    snapshot = getattr(get_runtime_context(), "glossary_snapshot", None)
    if not game_name and snapshot is not None:
        return [{"from": alias, "to": term.canonical, "confirmed": term.confirmed,
            "provenance": term.provenance, "origin": term.origin, "category": term.category}
            for library in snapshot.libraries for term in library.terms
            if term.provenance != "builtin" for alias in (term.aliases or (term.canonical,))]
    if game_name:
        ids = [str(game_name)]
    else:
        ids = runtime_enabled_glossary_ids()
    payload = _learned_term_payload_view().get("games", {})
    merged = []
    seen = set()
    for identity in ids:
        entry = payload.get(_glossary_entry_key(identity, payload), {})
        from twobyteasr.glossary.multilingual_terms import legacy_projection, locale
        mappings = legacy_projection(entry) if isinstance(entry, dict) else []
        for item in mappings:
            if not game_name and item.get('language'):
                context = get_runtime_context()
                code = locale(getattr(context, 'task_language', '') or getattr(context, 'requested_language', '') or 'zh')
                if item['language'] != code and not (item['language'] == 'und' and code.startswith('zh')):
                    continue
            if not (isinstance(item, dict) and item.get("from") and item.get("to")):
                continue
            key = (str(item["from"]), str(item["to"]))
            if key in seen:
                continue
            seen.add(key)
            merged.append(_normalized_learned_mapping(copy.deepcopy(item)))
    return merged


def user_confirmed_mappings_for_game(game_name=None):
    from twobyteasr.glossary.terminology import mapping_is_confirmed
    return [
        item for item in learned_mappings_for_game(game_name)
        if learned_mapping_provenance(item) == TERM_PROVENANCE_USER_CONFIRMED
        and mapping_is_confirmed(item, inferred_manual=True)
    ]


def learned_content_type(game_name=None):
    games = _learned_term_payload_view().get("games", {})
    entry = games.get(_glossary_entry_key(game_name or RUNTIME_GAME_NAME, games), {})
    return str(entry.get("content_type", "game")) if isinstance(entry, dict) else "game"


def ensure_learned_content(game_name, content_type="game"):
    """Create/update a content entry even before it has any learned mappings."""
    try:
        return bool(create_learned_content(game_name, content_type))
    except OSError:
        return False


def learned_canonical_terms(game_name=None):
    """Return saved canonical spellings as safe, evidence-gated glossary hints."""
    snapshot = getattr(get_runtime_context(), "glossary_snapshot", None)
    if not game_name and snapshot is not None:
        return list(snapshot.canonical_terms)
    result = []
    seen = set()
    for item in user_confirmed_mappings_for_game(game_name):
        if not item.get("correction_enabled", True):
            continue
        target = clean_glossary_term(item.get("to", ""))
        if 1 <= len(target) <= 18 and target not in seen:
            result.append(target)
            seen.add(target)
    return result


def enabled_glossary_adjudication_evidence():
    """Structured, read-only evidence for cloud disagreement adjudication."""
    snapshot = getattr(get_runtime_context(), "glossary_snapshot", None)
    if snapshot is not None:
        return snapshot.evidence()
    from twobyteasr.glossary.terminology import mapping_is_confirmed
    enabled_ids = runtime_enabled_glossary_ids()
    enabled_set = set(enabled_ids)
    games = []
    canonical_terms = []
    aliases = []
    corrections = []
    for name, profile in load_game_profiles().items():
        identity = runtime_game_identity(str(profile.get("identity", name)))
        if identity not in enabled_set:
            continue
        games.append(str(name))
        for item in profile.get("terms", []):
            if not isinstance(item, dict) or not item.get("correction_enabled", True):
                continue
            canonical = clean_subtitle_text(item.get("canonical", ""))
            if not canonical:
                continue
            canonical_terms.append(canonical)
            for alias in item.get("aliases", []):
                alias = clean_subtitle_text(alias)
                if alias and alias != canonical:
                    aliases.append({"alias": alias, "canonical": canonical})
    payload_games = _learned_term_payload_view().get("games", {})
    for identity in enabled_ids:
        entry = payload_games.get(identity, {}) if isinstance(payload_games, dict) else {}
        if not isinstance(entry, dict):
            continue
        game_name = clean_subtitle_text(entry.get("game", ""))
        if game_name:
            games.append(game_name)
        for item in entry.get("mappings", []):
            if (not isinstance(item, dict) or not item.get("correction_enabled", True)
                    or learned_mapping_provenance(item) != TERM_PROVENANCE_USER_CONFIRMED
                    or not mapping_is_confirmed(item, inferred_manual=True)):
                continue
            source = content_only(item.get("from", ""))
            target = content_only(item.get("to", ""))
            if not source or not target:
                continue
            canonical_terms.append(target)
            if source != target:
                corrections.append({
                    "wrong": source,
                    "correct": target,
                    "category": clean_subtitle_text(item.get("category", "")),
                    "origin": clean_subtitle_text(item.get("origin", "")),
                })
    return {
        "enabled_glossary_ids": enabled_ids,
        "game_or_content_names": list(dict.fromkeys(games)),
        "canonical_terms": list(dict.fromkeys(canonical_terms)),
        "aliases": list({(item["alias"], item["canonical"]): item for item in aliases}.values()),
        "wrong_to_correct_mappings": list({
            (item["wrong"], item["correct"]): item for item in corrections
        }.values()),
    }


@_glossary_write_locked
def add_learned_mapping(game_name, source, target, *, category="其他", origin="手动", evidence_metadata=None):
    """Add a confirmed mapping; manual canonical reentry may revise its case.

    Return whether storage changed. Imports and accepted AI evidence preserve an
    existing user spelling; direct manual canonical input is explicit intent.
    """
    from twobyteasr.glossary.terminology import mapping_is_confirmed
    from twobyteasr.glossary.learning_review import AUTO_ORIGIN
    if origin == AUTO_ORIGIN:
        raise ValueError("字幕修改只能生成候选，请在待确认区域明确加入术语库")
    def confirmed(item):
        return mapping_is_confirmed(item,
            inferred_manual=learned_mapping_provenance(item) == TERM_PROVENANCE_USER_CONFIRMED)
    source = clean_glossary_term(source)
    target = clean_glossary_term(target)
    if not source or not target:
        return False
    if evidence_metadata is None and not (source.casefold() == target.casefold() and clean_subtitle_text(origin) == "手动"):
        from twobyteasr.glossary.mapping_transaction import commit
        return bool(commit(sys.modules[__name__], game_name,
                           [{"from":source,"to":target,"category":category}],origin=clean_subtitle_text(origin) or "手动"))
    payload = load_learned_term_payload(strict=True)
    games = payload.setdefault("games", {})
    identity = _glossary_write_key(game_name, games)
    name = canonicalize_runtime_game_name(game_name)
    payload["schema"] = max(2, int(payload.get("schema", 1) or 1))
    payload["hidden_profile_ids"] = [
        str(item)
        for item in payload.get("hidden_profile_ids", [])
        if str(item).strip() and str(item) != identity
    ]
    entry = games.setdefault(
        identity, {"game": name, "mappings": []}
    )
    mappings = entry.setdefault("mappings", [])
    manual_canonical = (source.casefold() == target.casefold()
                        and clean_subtitle_text(origin) == "手动"
                        and evidence_metadata is None)
    if manual_canonical:
        # Check alias ownership before revising the display spelling. A name
        # already mapped to a different canonical must remain an explicit conflict.
        for item in mappings:
            if (confirmed(item)
                    and str(item.get("from", "")).casefold() == source.casefold()
                    and str(item.get("to", "")).casefold() != target.casefold()):
                raise ValueError(f"别名冲突：{source} 已指向 {item.get('to')}，不能同时指向 {target}。请先编辑原映射。")
        canonical_row = next((item for item in mappings
                              if str(item.get("from", "")).casefold() == source.casefold()
                              and str(item.get("to", "")).casefold() == target.casefold()), None)
        if canonical_row is not None:
            related = [item for item in mappings
                       if str(item.get("to", "")).casefold() == target.casefold()]
            if (canonical_row.get("from") != source
                    or any(item.get("to") != target for item in related)
                    or not confirmed(canonical_row)):
                return edit_learned_mapping(game_name,
                    (canonical_row.get("from"), canonical_row.get("to")), source, target,
                    category=category, origin=origin)
        else:
            # Only aliases may exist in older libraries. Confirming the canonical
            # itself also revises their targets in the same atomic write below.
            for item in mappings:
                if str(item.get("to", "")).casefold() == target.casefold():
                    item["to"] = target
    spellings = {str(item.get("to", "")) for item in mappings
                 if confirmed(item) and str(item.get("to", "")).casefold() == target.casefold()}
    if not manual_canonical and len(spellings) == 1:
        target = next(iter(spellings))
    for item in mappings:
        if item.get("from") == source and item.get("to") == target and confirmed(item):
            return False
        if (str(item.get("from", "")).casefold() == source.casefold()
                and confirmed(item)):
            if str(item.get("to", "")).casefold() == target.casefold():
                # A case variant import does not silently override an established
                # spelling. Explicit edits use edit_learned_mapping instead.
                return False
            raise ValueError(f"别名冲突：{source} 已指向 {item.get('to')}，不能同时指向 {target}。请先编辑原映射。")
    record = {
            "from": source,
            "to": target,
            "reason": "手动添加",
            "sources": ["user_manual"],
            "verification": "user_manual",
            "confirmed": True,
            "provenance": TERM_PROVENANCE_USER_CONFIRMED,
            "category": clean_subtitle_text(category) or "其他",
            "origin": clean_subtitle_text(origin) or "手动",
            "confirmation_action": "add",
            "updated": time.strftime("%Y-%m-%d"),
        }
    if evidence_metadata is not None:
        # Batch acceptance confirms use, not independent manual verification.
        for key in ('reason','sources','verification','category_key','task_id','priority','frequency_note'):
            if key in evidence_metadata:
                record[key]=copy.deepcopy(evidence_metadata[key])
    mappings.append(record)
    _touch_glossary_entry(entry, identity)
    os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
    atomic_write_json(LEARNED_TERMS_PATH, payload)
    return True


from twobyteasr.storage.guarded_publish import UNSPECIFIED as _NO_PREVIEW


def import_reviewed_mappings(game_name, records, *, expected=_NO_PREVIEW):
    """Apply the exact import preview as one all-or-nothing set."""
    from twobyteasr.glossary.mapping_transaction import commit
    return commit(sys.modules[__name__],game_name,records,expected=expected)


def confirm_learning_candidates(game_name, records):
    from twobyteasr.glossary.mapping_transaction import commit
    results = []
    commit(sys.modules[__name__],game_name,records,learning=True,outcomes=results)
    return results


def confirm_learning_candidate(game_name, source, target, *, category="其他", origin="用户确认"):
    from twobyteasr.glossary.mapping_transaction import commit
    changed = commit(sys.modules[__name__],game_name,[{"from":source,"to":target,"category":category}],
                     learning=True,origin=origin)
    return "saved" if changed else "exists"


@_glossary_write_locked
def review_legacy_mappings(game_name, keys, *, ignore=False):
    """Explicitly quarantine selected historical rows with an embedded backup."""
    payload = load_learned_term_payload(strict=True)
    games = payload.get("games", {})
    identity = _glossary_entry_key(game_name, games)
    entry = games.get(identity, {})
    wanted = {tuple(key) for key in keys}
    count = 0
    for row in entry.get("mappings", ()):
        if (row.get("from"), row.get("to")) in wanted:
            row.setdefault("learning_review_original", copy.deepcopy(row))
            row["review_status"] = "ignored" if ignore else "pending"
            count += 1
    if count:
        _touch_glossary_entry(entry, identity)
        atomic_write_json(LEARNED_TERMS_PATH, payload)
    return count


@_glossary_write_locked
def confirm_reference_terms(game_name, references):
    """Confirm canonical reference terms and their aliases in one atomic write.

    Existing user spellings, corrections and metadata stay owned by their rows.
    Candidate rows are promoted without dropping evidence. A conflicting alias
    is retained; a conflicting canonical is left for explicit review.
    Returns the number of canonical terms actually confirmed, not alias rows.
    """
    from twobyteasr.glossary.terminology import mapping_is_confirmed

    if not game_name or not references:
        return 0
    payload = load_learned_term_payload(strict=True)
    games = payload.setdefault('games', {})
    identity = _glossary_write_key(game_name, games)
    entry = games.setdefault(identity, {'game': canonicalize_runtime_game_name(game_name), 'mappings': []})
    mappings = entry.setdefault('mappings', [])
    by_source = {}
    spellings = {}
    for record in mappings:
        if not isinstance(record, dict):
            continue
        by_source.setdefault(str(record.get('from', '')).casefold(), []).append(record)
        if mapping_is_confirmed(record, inferred_manual=learned_mapping_provenance(record) == TERM_PROVENANCE_USER_CONFIRMED):
            spellings.setdefault(str(record.get('to', '')).casefold(), str(record.get('to', '')))
    hidden = {str(name).casefold() for name in entry.get('hidden_reference_terms', [])}
    # Use the normal hidden-reference reader too (legacy profiles use a separate key).
    hidden.update(str(name).casefold() for name in hidden_reference_terms_for_game(game_name))
    added, seen, dirty = 0, set(), False
    for reference in references:
        name = clean_glossary_term(reference.get('name', ''))
        key = name.casefold()
        if not name or key in seen or key in hidden or reference.get('hidden'):
            continue
        seen.add(key)
        target = spellings.get(key, name)
        owned = by_source.get(key, [])
        if any(mapping_is_confirmed(row, inferred_manual=learned_mapping_provenance(row) == TERM_PROVENANCE_USER_CONFIRMED)
               and str(row.get('to', '')).casefold() != key for row in owned):
            continue
        already = any(mapping_is_confirmed(row, inferred_manual=learned_mapping_provenance(row) == TERM_PROVENANCE_USER_CONFIRMED)
                      and str(row.get('to', '')).casefold() == key for row in owned)
        aliases = list(dict.fromkeys([name, *[clean_glossary_term(a) for a in reference.get('aliases', ()) if a]]))
        for alias in aliases:
            if not alias:
                continue
            rows = by_source.get(alias.casefold(), [])
            if any(mapping_is_confirmed(row, inferred_manual=learned_mapping_provenance(row) == TERM_PROVENANCE_USER_CONFIRMED) for row in rows):
                continue  # Never redirect an established mapping, including a conflicting alias.
            record = next((row for row in rows if str(row.get('to', '')).casefold() == key), None)
            if record is None:
                record = {'from': alias, 'to': target,
                          'category': clean_subtitle_text(reference.get('category', '其他')) or '其他',
                          'reason': str(reference.get('reason') or '确认参考词条'),
                          'sources': list(reference.get('sources') or ([reference['source']] if reference.get('source') else [])),
                          'verification': str(reference.get('verification') or 'reference_confirmed')}
                mappings.append(record)
                dirty = True
                by_source.setdefault(alias.casefold(), []).append(record)
            dirty = True
            record.update(confirmed=True, provenance=TERM_PROVENANCE_USER_CONFIRMED,
                          confirmation_action="reference_review", review_status="accepted",
                          origin='用户确认', updated=time.strftime('%Y-%m-%d'))
        if not already:
            added += 1
        spellings.setdefault(key, target)
    if dirty:
        payload['schema'] = max(2, int(payload.get('schema', 1) or 1))
        _touch_glossary_entry(entry, identity)
        os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
        atomic_write_json(LEARNED_TERMS_PATH, payload)
    return added


@_glossary_write_locked
def edit_learned_mapping(game_name, old_key, source, target, *, category="其他", origin=None, correction_enabled=None, emphasis_enabled=None):
    """One atomic edit, including case-only edits and existing aliases."""
    source, target = clean_glossary_term(source), clean_glossary_term(target)
    if not source or not target:
        return False
    payload = load_learned_term_payload(strict=True)
    games = payload.get("games", {})
    identity = _glossary_entry_key(game_name, games)
    entry = games.get(identity, {})
    records = entry.get("mappings", [])
    if any(tuple(old_key) in {tuple(k) for k in c.get('legacy_keys', ())} for c in entry.get('concepts', ())):
        raise ValueError('此词条已使用概念和语言名称管理，请在“名称与译名”中编辑，避免旧映射覆盖多语言内容。')
    old = next((row for row in records if (row.get("from"), row.get("to")) == tuple(old_key)), None)
    if old is None:
        return False
    for row in records:
        if row is not old and str(row.get("from", "")).casefold() == source.casefold() and str(row.get("to", "")).casefold() != target.casefold():
            raise ValueError(f"别名冲突：{source} 已指向 {row.get('to')}。")
    previous_target = str(old.get("to", ""))
    old.update({"from": source, "to": target, "category": clean_subtitle_text(category) or "其他",
                "confirmed": True, "provenance": TERM_PROVENANCE_USER_CONFIRMED,
                "confirmation_action": "edit", "review_status": "accepted",
                "updated": time.strftime("%Y-%m-%d")})
    if correction_enabled is not None:
        old['correction_enabled'] = bool(correction_enabled)
    if emphasis_enabled is not None:
        old['emphasis_enabled'] = bool(emphasis_enabled)
    if origin is not None:
        old["origin"] = clean_subtitle_text(origin)
    if previous_target.casefold() == target.casefold():
        for row in records:
            if str(row.get("to", "")).casefold() == previous_target.casefold():
                row["to"] = target
    entry["mappings"] = list({(row.get("from"), row.get("to")): row for row in records}.values())
    _touch_glossary_entry(entry, identity)
    atomic_write_json(LEARNED_TERMS_PATH, payload)
    return True


@_glossary_write_locked
def persist_learned_mappings(game_name, mappings):
    from twobyteasr.glossary.terminology import mapping_is_confirmed
    if not game_name or not mappings:
        return
    payload = load_learned_term_payload(strict=True)
    payload["schema"] = max(2, int(payload.get("schema", 1) or 1))
    games = payload.setdefault("games", {})
    identity = _glossary_write_key(game_name, games)
    entry = games.setdefault(identity, {"game": game_name, "mappings": []})
    existing = {
        (str(item.get("from", "")).casefold(), str(item.get("to", "")).casefold()): item
        for item in entry.get("mappings", [])
        if isinstance(item, dict)
    }
    blocked = (
        active_blocked_mapping_pairs()
        if runtime_game_identity(game_name) == runtime_game_identity(RUNTIME_GAME_NAME)
        else set()
    )
    report = {"added": 0, "protected": 0, "conflicts": []}
    protected_aliases = {}
    target_spellings = {}
    def index_confirmed(row, key):
        if learned_mapping_provenance(row) == TERM_PROVENANCE_USER_CONFIRMED and mapping_is_confirmed(row,inferred_manual=True):
            protected_aliases.setdefault(key[0], []).append(row)
            target_spellings.setdefault(key[1], set()).add(str(row.get("to", "")))
    for key, row in existing.items():
        index_confirmed(row, key)
    for mapping in mappings:
        key = (str(mapping.get("from", "")).casefold(), str(mapping.get("to", "")).casefold())
        if not all(key) or (content_only(key[0]), content_only(key[1])) in blocked:
            continue
        protected = protected_aliases.get(key[0], ())
        if protected:
            report['protected'] += 1
            targets = list(dict.fromkeys(str(row.get('to', '')) for row in protected))
            if any(target.casefold() != key[1] for target in targets):
                report['conflicts'].append({'alias': str(mapping.get('from', '')),
                                           'existing': targets, 'incoming': str(mapping.get('to', ''))})
            continue
        canonical_spellings = target_spellings.get(key[1], ())
        canonical_target = next(iter(canonical_spellings)) if len(canonical_spellings) == 1 else clean_subtitle_text(mapping['to'])
        report['added'] += key not in existing
        existing[key] = {
            "from": clean_subtitle_text(mapping["from"]),
            "to": canonical_target,
            "reason": clean_subtitle_text(mapping.get("reason", "联网术语核验"))[:160],
            "sources": list(mapping.get("sources", ()))[:5],
            "verification": mapping.get("verification", "web_source"),
            "confirmed": bool(mapping.get("confirmed", False)),
            "provenance": (
                str(mapping.get("provenance"))
                if str(mapping.get("provenance", "")).lower() in _TERM_PROVENANCES
                else (
                    TERM_PROVENANCE_USER_CONFIRMED
                    if learned_mapping_provenance(mapping) == TERM_PROVENANCE_USER_CONFIRMED
                    else TERM_PROVENANCE_CANDIDATE
                )
            ),
            "category": clean_subtitle_text(mapping.get("category", "其他")) or "其他",
            "origin": clean_subtitle_text(
                mapping.get("origin")
                or (
                    "AI 学习"
                    if str(mapping.get("verification", "")).startswith("ai_")
                    else ("官方" if mapping.get("verification") == "web_official" else "用户确认")
                )
            ),
            "updated": time.strftime("%Y-%m-%d"),
        }
        index_confirmed(existing[key],key)
    entry["mappings"] = sorted(existing.values(), key=lambda item: (item["to"], item["from"]))
    _touch_glossary_entry(entry, identity)
    try:
        os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
        atomic_write_json(LEARNED_TERMS_PATH, payload)
    except OSError as exc:
        # 本批已核验映射仍可使用；只是不带到下一批，不能因此重跑联网 API。
        print(f"   [警告] 已学习术语未能持久保存：{exc}")
        report['save_error'] = str(exc)
    if report['conflicts']:
        print(f"   [术语冲突] {len(report['conflicts'])} 个别名指向不同规范词；已保留用户确认写法。")
    return report


@_glossary_write_locked
def delete_learned_mappings(game_name, mapping_keys):
    """删除用户在管理窗口中明确选中的学习映射。"""
    payload = load_learned_term_payload(strict=True)
    games = payload.get("games", {})
    identity = _glossary_entry_key(game_name, games)
    entry = games.get(identity)
    if not isinstance(entry, dict):
        return 0
    keys = {
        (str(source), str(target))
        for source, target in mapping_keys
    }
    before = list(entry.get("mappings", []))
    entry["mappings"] = [
        item
        for item in before
        if (
            str(item.get("from", "")),
            str(item.get("to", "")),
        )
        not in keys
    ]
    removed = len(before) - len(entry["mappings"])
    if removed:
        _touch_glossary_entry(entry, identity)
        os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
        atomic_write_json(LEARNED_TERMS_PATH, payload)
    return removed


@_glossary_write_locked
def delete_learned_game(game_name):
    """Remove one user-created content entry and all of its learned mappings."""
    payload = load_learned_term_payload(strict=True)
    games = payload.get("games", {})
    identity = _glossary_entry_key(game_name, games)
    if not identity:
        return False
    if not isinstance(games, dict) or identity not in games:
        return False
    del games[identity]
    try:
        os.makedirs(os.path.dirname(LEARNED_TERMS_PATH), exist_ok=True)
        atomic_write_json(LEARNED_TERMS_PATH, payload)
    except OSError:
        return False
    return True


def prepared_learned_mappings(segments, game_name=None):
    """把已核验学习词转换成本次稿件可安全应用的映射。"""
    if not game_name and getattr(get_runtime_context(), "glossary_snapshot", None) is not None:
        # Confirmed mappings execute through the literal shared resolver;
        # unconfirmed suggestions must not enter the old substring loop.
        return []
    result = []
    blocked = active_blocked_mapping_pairs()
    for item in user_confirmed_mappings_for_game(game_name):
        if not item.get("correction_enabled", True):
            continue
        source = content_only(item.get("from", ""))
        target = content_only(item.get("to", ""))
        if not source or not target or source == target or (source, target) in blocked:
            continue
        occurrence_ids = [
            segment.segment_id
            for segment in segments
            if source in content_only(segment.text)
        ]
        if not occurrence_ids:
            continue
        confirmed = bool(item.get("confirmed", False))
        result.append(
            {
                "from": source,
                "to": target,
                "source_ids": occurrence_ids,
                # 用户确认词或本批重复出现时全文统一；单次联网学习词只改命中段。
                "apply_all": confirmed or len(occurrence_ids) >= 2,
                "reason": item.get("reason", "已学习术语"),
                "sources": list(item.get("sources", ())),
                "verification": item.get("verification", "learned"),
                "confirmed": confirmed,
            }
        )
        RUNTIME_DISCOVERED_TERMS.add(target)
    return result


def active_canonical_replacements():
    if getattr(get_runtime_context(), "glossary_snapshot", None) is not None:
        # Segment normalization owns aligned replacement. Running a second
        # substring implementation here would reintroduce chains/conflicts.
        return ()
    if not RUNTIME_ENABLE_DOMAIN_TERMS:
        return ()
    pairs = [
        (item["source"], item["target"])
        for item in active_profile_alias_rules()
        if item["mode"] == "global"
    ]
    return tuple(dict.fromkeys(pairs))


def active_contextual_alias_map():
    return {
        item["source"]: item["target"]
        for item in active_profile_alias_rules()
        if item["mode"] == "contextual"
    }


def apply_active_canonical_replacements(text):
    # Older tasks with no glossary snapshot still use these two contextual
    # exceptions. Snapshot-based runs have already resolved all occurrences.
    pairs = active_canonical_replacements()
    if not pairs:
        return text
    for source, target in pairs:
        if source == "爆米花":
            text = re.sub(r"爆米花(?!爆破)", target, text)
        else:
            text = text.replace(source, target)
    # PVP 口语中的“挂寄生”只在明确技能搭配里修正。
    return re.sub(r"刮(?=(?:个|一层|两层|三层|几层)?寄生)", "挂", text)


def runtime_content_profile_signature():
    from twobyteasr.subtitle_rules.number_fidelity import RULE_VERSION, preference
    signature = {
        "game": clean_subtitle_text(RUNTIME_GAME_NAME),
        "domain_terms": bool(RUNTIME_ENABLE_DOMAIN_TERMS),
        "enabled_glossary_ids": sorted(runtime_enabled_glossary_ids()),
        "expected_speakers": int(RUNTIME_EXPECTED_SPEAKERS),
        "dialogue_coverage_mode": str(RUNTIME_DIALOGUE_COVERAGE_MODE),
        "numeric_policy": {"version": RULE_VERSION, "enabled": preference()},
    }
    snapshot = getattr(get_runtime_context(), "glossary_snapshot", None)
    if snapshot is not None:
        signature["terminology_snapshot"] = snapshot.summary()
    from twobyteasr.recognition.content_scene import runtime_content_scene
    signature["resolved_context"] = runtime_content_scene().to_dict()
    return signature


def runtime_settings_snapshot():
    """Non-secret effective settings, suitable for a per-media task report."""
    from twobyteasr.recognition.text_ai_plan import text_ai_plan
    context = get_runtime_context()
    plan = text_ai_plan(context.asr_settings_snapshot or RUNTIME_SETTINGS, purpose=context.recognition_purpose)
    disabled = dict(provider="disabled", model="", base_url="")
    polish_settings = polish_llm_settings() if plan.polish else disabled
    group_settings = group_llm_settings() if plan.group else disabled
    return {
        "config_file": RUNTIME_SETTINGS_PATH,
        "config_warnings": list(RUNTIME_SETTINGS_WARNINGS),
        "subtitle_language": {"requested_language": context.requested_language,
                              "subtitle_output": context.subtitle_output,
                              "translation_target": context.translation_script},
        "models": {
            "primary_asr_backend": PRIMARY_ASR_BACKEND,
            "qwen_asr_backend": QWEN_ASR_BACKEND,
            "qwen_asr_model": QWEN_ASR_MODEL,
            "qwen_asr_api_provider": RUNTIME_SETTINGS["models"].get(
                "qwen_asr_api_provider", "dashscope"
            ),
            "qwen_asr_api_protocol": RUNTIME_SETTINGS["models"].get(
                "qwen_asr_api_protocol", "dashscope_multimodal"
            ),
            "qwen_asr_api_model": QWEN_ASR_API_MODEL,
            "qwen_asr_api_url": QWEN_ASR_API_URL,
            "firered_asr_backend": FIRERED_ASR_BACKEND,
            "qwen_alignment_profile": ((context.asr_settings_snapshot or RUNTIME_SETTINGS).get('models') or {}).get('qwen_alignment_profile'),
            "resolved_qwen_alignment_backend": (selected_qwen_aligner_backend() if FIRERED_ASR_BACKEND in
                                               {'qwen_aligner', 'qwen_ultra_aligner', 'qwen_ultra_head'} else None),
            "polish_provider": polish_settings["provider"],
            "polish_model": polish_settings["model"],
            "polish_base_url": polish_settings["base_url"],
            "group_provider": group_settings["provider"],
            "group_model": group_settings["model"],
            "group_base_url": group_settings["base_url"],
        },
        "switches": {
            "enable_ai_polish": plan.polish,
            "enable_qwen_asr_reference": bool(USE_QWEN_ASR_REFERENCE),
            "enable_firered_boundary_refinement": bool(USE_FIRERED_BOUNDARY_REFINEMENT),
            # The task plan, not the global switch: a step without a key runs locally (2026-10-15).
            "use_ai_grouping": plan.group,
            "unified_glm_processing": bool(
                RUNTIME_SETTINGS["switches"].get("unified_glm_processing", True)
            ),
            "show_speaker_labels_in_srt": bool(SHOW_SPEAKER_LABELS_IN_SRT),
            "output_review_track": bool(RUNTIME_OUTPUT_REVIEW_TRACK),
            "dialogue_coverage_mode": str(RUNTIME_DIALOGUE_COVERAGE_MODE),
        },
        "cache": {
            "force_refresh_polish": bool(RUNTIME_FORCE_REFRESH_POLISH_CACHE),
            "force_refresh_group": bool(RUNTIME_FORCE_REFRESH_GROUP_CACHE),
        },
        "performance": {
            "parallel_cloud_batches": bool(PARALLEL_CLOUD_BATCHES),
            "cloud_batch_workers": int(CLOUD_BATCH_WORKERS),
            "parallel_cpu_vad": bool(PARALLEL_CPU_VAD),
            "moss_parallel_workers": 1,
            "moss_inference_mode": "full_context",
            "moss_parallel_min_vram_gb": float(MOSS_PARALLEL_MIN_VRAM_GB),
            "qwen_asr_batch_size": int(QWEN_ASR_BATCH_SIZE),
            "parallel_gpu_asr": bool(PARALLEL_GPU_ASR),
            "parallel_gpu_asr_min_vram_gb": float(PARALLEL_GPU_ASR_MIN_VRAM_GB),
        },
        "content_profile": runtime_content_profile_signature(),
    }


def begin_media_report(media_path, cache_context):
    task_reporting.begin_media_report(
        media_path,
        cache_context,
        runtime_settings_snapshot(),
    )


def finish_media_report(status, **result):
    return task_reporting.finish_media_report(status, **result)


# 字幕风格来自人工校正样本：以约 8 字的完整语义块为目标。
RUN_REVIEW_ITEMS = _DEFAULT_RUNTIME_CONTEXT.review_items


def reset_review_items():
    runtime_items = get_runtime_context().review_items
    runtime_items.clear()
    if RUN_REVIEW_ITEMS is not runtime_items:
        RUN_REVIEW_ITEMS.clear()
    local_items = getattr(_REVIEW_ITEM_LOCAL, "items", None)
    if local_items is not None:
        local_items.clear()


def pause_exit(code=0):
    raise SystemExit(code)


def load_runtime_game_history():
    from twobyteasr.glossary.catalog_metadata import recent_games
    return recent_games(PROFILE_HISTORY_PATH)


def save_runtime_game_history(game_name):
    game_name = canonicalize_runtime_game_name(game_name)
    if not game_name:
        return
    recent = [game_name]
    current_identity = runtime_game_identity(game_name)
    recent.extend(
        value
        for value in load_runtime_game_history()
        if runtime_game_identity(value) != current_identity
    )
    try:
        os.makedirs(os.path.dirname(PROFILE_HISTORY_PATH), exist_ok=True)
        atomic_write_json(PROFILE_HISTORY_PATH, {"recent_games": recent[:12]})
    except OSError as exc:
        print(f"   [警告] 内容历史未保存，不影响本批识别：{exc}")


def delete_runtime_game_history(game_name):
    """Remove one content name from the user-maintained recent-content list."""
    identity = runtime_game_identity(canonicalize_runtime_game_name(game_name))
    if not identity:
        return False
    before = load_runtime_game_history()
    recent = [value for value in before if runtime_game_identity(value) != identity]
    if len(recent) == len(before):
        return False
    try:
        os.makedirs(os.path.dirname(PROFILE_HISTORY_PATH), exist_ok=True)
        atomic_write_json(PROFILE_HISTORY_PATH, {"recent_games": recent[:12]})
    except OSError:
        return False
    return True


def detect_timeline_fps(media_path):
    """直接选视频时读取真实帧率；纯音频沿用 60 fps 兜底。"""
    ffprobe_path = shutil.which("ffprobe")
    if not ffprobe_path:
        return TIMELINE_FPS
    command = [
        ffprobe_path,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=avg_frame_rate",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        media_path,
    ]
    try:
        result = run_hidden_subprocess(
            command,
            purpose="ffprobe timeline fps",
            runner=subprocess.run,
            check=True,
            capture_output=True,
            text=True,
            timeout=20,
        )
        value = result.stdout.strip().splitlines()[0]
        numerator, denominator = value.split("/", 1)
        fps = float(numerator) / float(denominator)
        if 10.0 <= fps <= 240.0:
            print(f"   检测到视频时间轴：{fps:.6g} fps。")
            return fps
    except Exception:
        pass
    print(f"   未检测到视频帧率，按 {TIMELINE_FPS:.6g} fps 对齐。")
    return TIMELINE_FPS


def output_paths_for_media(media_path):
    file_dir = os.path.dirname(media_path)
    base_name = os.path.splitext(os.path.basename(media_path))[0]
    return (
        os.path.join(file_dir, f"{base_name}_剪映文稿.txt"),
        os.path.join(file_dir, f"{base_name}_剪映文稿.srt"),
    )


def format_elapsed(seconds):
    seconds = max(0, int(round(float(seconds))))
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}小时{minutes:02d}分{secs:02d}秒"
    if minutes:
        return f"{minutes}分{secs:02d}秒"
    return f"{secs}秒"


def run_timed_stage(index, total, label, resource, runner):
    cancellation_token = (
        get_runtime_context().cancellation_token or RUNTIME_CANCELLATION_TOKEN
    )
    if cancellation_token is not None:
        cancellation_token.raise_if_cancelled()
    print(f"\n[阶段 {index}/{total}] {label}（{resource}）", flush=True)
    started = time.perf_counter()
    record_run_event(
        "stage_started",
        index=index,
        total=total,
        label=label,
        resource=resource,
    )
    try:
        value = runner()
    except BaseException as exc:
        elapsed = time.perf_counter() - started
        cancelled = isinstance(exc, KeyboardInterrupt) or exc.__class__.__name__ == "CancelledError"
        record_run_event(
            "stage_cancelled" if cancelled else "stage_failed",
            index=index,
            label=label,
            elapsed_seconds=round(elapsed, 3),
            error=redact_runtime_secrets(exc),
            traceback=redact_runtime_secrets(traceback.format_exc()),
        )
        raise
    from twobyteasr.recognition.vad import VadRegions, completion_label
    execution = {}
    if isinstance(value, VadRegions):
        execution = value.execution
        label = completion_label(value)
        get_runtime_context().vad_execution = dict(execution)
    pending_ranges = getattr(value, "pending_ranges", ())
    if pending_ranges:
        execution = {**execution, "pending_ranges": pending_ranges}
    elapsed = time.perf_counter() - started
    record_run_event(
        "stage_completed",
        index=index,
        label=label,
        elapsed_seconds=round(elapsed, 3),
        **execution,
    )
    state = "部分完成，断句待重试" if pending_ranges else "阶段完成"
    print(f"[{state}] {label}：{format_elapsed(elapsed)}", flush=True)
    return value


def check_runtime():
    from importlib.metadata import PackageNotFoundError, version as package_version
    missing = []
    # Only dependencies used by this GUI/queue interpreter belong here.
    # Selected engines are checked in their actual worker interpreter by the
    # pipeline, in source and frozen mode alike. Never import a model here.
    packages = ["pypinyin", "requests", "jieba", "PySide6", "QtAwesome",
                "numpy", "Pillow", "jsonschema", "psutil", "av"]
    frozen = bool(getattr(sys, "frozen", False))
    repair_hint = ("请使用安装包修复或重新安装主程序。" if frozen else
        f'请执行：\n"{sys.executable}" -m pip install -r requirements-main.txt\n'
        '或运行 setup_environment.bat / repair_environment.bat 修复主程序环境。')
    module_aliases = {
        "PySide6": "PySide6",
        "QtAwesome": "qtawesome",
        "Pillow": "PIL.ImageFont",
    }
    for package_name in packages:
        if frozen:
            try:
                __import__(module_aliases.get(package_name, package_name))
            except (ImportError, OSError):
                missing.append(package_name)
            continue
        try:
            package_version(package_name)
        except PackageNotFoundError:
            missing.append(package_name)
    if missing:
        raise RuntimeError(
            f"主程序运行环境（{sys.executable}）缺少依赖："
            + ", ".join(missing)
            + "\n" + repair_hint
        )
    # A dist-info directory alone does not prove the Pillow native modules
    # needed by layout/save work. Check this small import before running ASR.
    try:
        from PIL import ImageFont
        ImageFont.load_default(size=16).getbbox("字幕")
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            f"主程序运行环境（{sys.executable}）的 Pillow 字体依赖不可用：{exc}。\n"
            + repair_hint
        ) from exc
    for executable in ("ffmpeg", "ffprobe"):
        resolved = shutil.which(executable)
        if resolved is None:
            raise RuntimeError(f"缺少 {executable}，请先加入 PATH。")
        # 可执行性验证：部分环境（winget 安装中断/缺运行库）下 exe 会
        # 0xc0000005 崩溃，运行中才暴露。提前探测并给出明确提示。
        try:
            completed = run_hidden_subprocess(
                [resolved, "-version"],
                purpose=f"{executable} runtime check",
                runner=subprocess.run,
                capture_output=True,
                timeout=20,
            )
        except (OSError, subprocess.SubprocessError):
            completed = None
        if completed is None or completed.returncode not in (0, 1):
            raise RuntimeError(
                f"{executable} 无法正常运行（可能已损坏或缺少运行库）。\n"
                "请重新安装 FFmpeg：\n"
                "  winget uninstall Gyan.FFmpeg\n"
                "  winget install Gyan.FFmpeg\n"
                "或从 https://www.gyan.dev/ffmpeg/builds/ 下载完整版解压到 C:\\ffmpeg\\bin"
            )


# Trying every offset costs about the cube of the length: one 922-character
# turn took 38-220 s (2026-12-12). A sentence is far shorter than this.
LONG_ALTERNATE_CHARACTERS = 120


def _long_alternate_window(primary, alternate):
    """The stretch of ``alternate`` beside a long line, from one alignment.

    A neighbour's words before or after the line are left out; words heard in
    the middle of it stay and lower the score.
    """
    def matches(left, right):
        return SequenceMatcher(None, left, right, autojunk=False).get_matching_blocks()

    solid = [block for block in matches(primary, alternate) if block.size >= 2]
    if not solid:
        return "", 0.0
    first, last = solid[0], solid[-1]
    tail = len(primary) - last.a - last.size
    window = alternate[max(0, first.b - first.a):last.b + last.size + tail]
    sounds = [[phonetic_text(char) or char for char in text] for text in (primary, window)]
    ratios = [2.0 * sum(block.size for block in matches(left, right)) / (len(left) + len(right))
              for left, right in ((primary, window), sounds)]
    return window, max(ratios) * 0.75 + min(ratios) * 0.25


def best_alternate_window(primary, raw_alternate):
    """裁掉时间窗中串入的邻句字，只保留最像当前语音段的一小段。"""
    primary_content = content_only(primary)
    alternate_content = content_only(raw_alternate)
    if not primary_content or not alternate_content:
        return "", 0.0
    if primary_content in alternate_content:
        # A same-length exact hit already achieves the maximum possible score.
        # No phonetic search over neighboring sentences can improve it.
        return primary_content, 1.0

    if len(primary_content) > LONG_ALTERNATE_CHARACTERS:
        return _long_alternate_window(primary_content, alternate_content)

    target_length = len(primary_content)
    minimum_length = max(1, target_length - 2)
    maximum_length = min(len(alternate_content), target_length + 2)
    best_text = ""
    best_score = 0.0
    primary_phonetics = phonetic_text(primary_content)
    for window_length in range(minimum_length, maximum_length + 1):
        for start in range(0, len(alternate_content) - window_length + 1):
            window = alternate_content[start : start + window_length]
            text_similarity = SequenceMatcher(
                None, primary_content, window, autojunk=False
            ).ratio()
            phonetic_similarity = SequenceMatcher(
                None,
                primary_phonetics,
                phonetic_text(window),
                autojunk=False,
            ).ratio()
            # 除非明显更像，否则优先保留与主识别接近的完整句长。
            length_penalty = abs(window_length - target_length) * 0.060
            score = (
                max(text_similarity, phonetic_similarity) * 0.75
                + min(text_similarity, phonetic_similarity) * 0.25
                - length_penalty
            )
            if score > best_score:
                best_score = score
                best_text = window
    return best_text, best_score


def load_glossary():
    if not os.path.exists(GLOSSARY_PATH):
        print("   未找到 glossary.txt，本次不使用专名参考。")
        return []

    # glossary.txt 是用户可编辑文件，Windows 记事本可能以 GBK/GB18030 保存；
    # 严格 UTF-8 解码失败会中断整个校对阶段，这里按常见编码逐级回退。
    raw = open(GLOSSARY_PATH, "rb").read()
    text = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        print("   [警告] glossary.txt 无法按 UTF-8/GBK 解码，使用替换字符继续。")
        text = raw.decode("utf-8", errors="replace")
    terms = [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]

    if len(terms) > 200:
        print("   [警告] glossary.txt 超过 200 行，本次只读取前 200 行。")
        terms = terms[:200]
    print(f"   已读取 {len(terms)} 个弱参考专名。")
    return terms


def load_content_context(media_title=""):
    """One task-owned, locally resolved scene; no implicit web permission."""
    from twobyteasr.recognition.content_scene import runtime_content_scene
    scene = runtime_content_scene()
    context = f"{scene.summary()}; 素材标题：{media_title}。已确认且语境适用的别名按词库规范名称；其他纠错需输入证据，未知或混合领域不擅自选游戏。"
    print(f"   [项目背景] {context}")
    return context


def load_verified_game_terms():
    """从所选游戏的结构化配置读取核验词，不要求剪辑者修改 TXT。"""
    if not RUNTIME_ENABLE_DOMAIN_TERMS:
        print("   [游戏词表] 本次未启用，不读取游戏专名配置。")
        return []
    terms = active_profile_terms()
    if not terms:
        print(
            f"   [游戏词表] 《{RUNTIME_GAME_NAME}》没有本地核验表；"
            "仅使用联网高置信候选与本地安全门。"
        )
        return []
    print(f"   已读取 {len(terms)} 个《{RUNTIME_GAME_NAME}》核验游戏词。")
    return terms


def repair_with_contextual_profile_aliases(segments):
    """短日常词只有在独立 ASR 明确写出目标专名时才替换。"""
    alias_map = active_contextual_alias_map()
    if not alias_map:
        return segments
    changes = []
    for segment in segments:
        references = [
            content_only(value)
            for value in (
                segment.firered_text,
                segment.qwen_asr_text,
                segment.firered_llm_text,
                segment.alternate_text,
            )
            if content_only(value)
        ]
        for source, target in alias_map.items():
            if source not in content_only(segment.text):
                continue
            exact_support = sum(target in value for value in references)
            if exact_support < 1:
                continue
            before = segment.text
            segment.text = clean_subtitle_text(segment.text.replace(source, target))
            if segment.text != before:
                changes.append((source, target))
    if changes:
        sample = "、".join(f"{source}→{target}" for source, target in changes[:12])
        print(f"   [语境术语修正] 独立 ASR 支持 {len(changes)} 处；示例：{sample}。")
    return segments


def repair_with_verified_game_terms(segments, verified_terms):
    """用核验词+读音+独立 ASR 支持修专名；无证据时绝不猜。"""
    changes = []
    contextual_aliases = active_contextual_alias_map()
    terms = sorted(
        {content_only(term) for term in verified_terms if content_only(term)},
        key=len,
        reverse=True,
    )
    for segment in segments:
        for _ in range(3):
            text = content_only(segment.text)
            references = [
                content_only(value)
                for value in (
                    segment.firered_text,
                    segment.qwen_asr_text,
                    segment.firered_llm_text,
                )
                if content_only(value)
            ]
            best = None
            for target in terms:
                target_sound = phonetic_text(target)
                exact_reference_support = (
                    target not in text and any(target in value for value in references)
                )
                for length in range(max(2, len(target) - 1), len(target) + 2):
                    for start in range(0, len(text) - length + 1):
                        source = text[start : start + length]
                        if (
                            source in terms
                            or source == target
                            or source in target
                            or target in source
                        ):
                            continue
                        source_sound = phonetic_text(source)
                        similarity = SequenceMatcher(
                            None,
                            source_sound,
                            target_sound,
                            autojunk=False,
                        ).ratio()
                        independent_support = exact_reference_support and similarity >= 0.76
                        contextual_target = contextual_aliases.get(source) == target
                        near_exact_official = (
                            len(source) == len(target)
                            and similarity >= 0.96
                            and target[-1:] in GLOBAL_DOMAIN_TERM_SUFFIXES
                            and not contextual_target
                        )
                        if not (independent_support or near_exact_official):
                            continue
                        candidate = (
                            int(independent_support),
                            similarity,
                            len(target),
                            -start,
                            start,
                            source,
                            target,
                            "独立ASR+核验词" if independent_support else "严格近音+核验词",
                        )
                        if best is None or candidate[:4] > best[:4]:
                            best = candidate
            if best is None:
                break
            _, similarity, _, _, start, source, target, basis = best
            if getattr(get_runtime_context(), "glossary_snapshot", None) is not None:
                # A fuzzy dictionary hit is a review candidate, including when
                # another model supports it. Only explicit confirmed mappings
                # and case variants execute in the shared local resolver.
                add_review_item(segment.start, "术语候选", f"{source} → {target}；{basis}，需确认纠错映射",
                    segment.text, priority=1, severity="review")
                record_run_event("terminology_fuzzy_candidate", segment_id=segment.segment_id,
                    source=source, target=target, basis=basis, similarity=round(similarity, 4), applied=False)
                break
            before = segment.text
            # segment.text 已被 normalize 成紧凑正文，content_only 的位置在这里一致。
            segment.text = clean_subtitle_text(
                text[:start] + target + text[start + len(source) :]
            )
            changes.append(
                (segment.segment_id, source, target, similarity, basis, before, segment.text)
            )
    if changes:
        sample = "、".join(
            f"{source}→{target}"
            for _, source, target, _, _, _, _ in changes[:12]
        )
        print(f"   [核验词修正] 共 {len(changes)} 处；示例：{sample}。")
    return segments


# Re-export each stage's declared API. Stages never register themselves back into this module.
from twobyteasr.recognition.cache import (
    stable_digest, file_digest, _redact_runtime_secrets, redact_runtime_secrets, begin_run_event_log,
    end_run_event_log, record_run_event, add_run_event_observer, remove_run_event_observer,
    run_event_observer, media_cache_context, decode_audio_to_array, load_shared_audio,
    cache_stage_signature, atomic_write_json, run_cached_stage, api_stage_force_refresh,
    run_cached_api_batch, cached_stage_is_valid, store_cached_stage_value, cleanup_old_cache,
)
from twobyteasr.subtitle_rules.text_rules import (
    clean_subtitle_text, format_subtitle_display_text, CHINESE_NUMBER_DIGITS, CHINESE_NUMBER_UNITS,
    NUMBER_CONTEXT_SUFFIXES, OUTPUT_ARABIC_NUMBER_SUFFIXES, OUTPUT_ARABIC_STANDALONE_VALUES,
    OUTPUT_ARABIC_LARGE_NUMBER_MIN_VALUE, CORRECTION_PROTECTED_QUANTITY_UNITS, BOUNDARY_COHESION_TERMS,
    BOUNDARY_MOVE_BEFORE_TERMS, simplify_chinese, chinese_numeral_value, format_arabic_quantity,
    normalize_chinese_numbers, numeral_token_keys, unwanted_arabic_format_values,
    introduces_unverified_numeral, quantity_expression_keys, asr_candidate_support_count,
    contextual_quantity_change_is_supported, excessive_repetition_patterns,
    EXCESSIVE_REPETITION_PATTERNS, has_excessive_adjacent_repetitions,
    collapse_excessive_adjacent_repetitions, normalize_output_text, OVERLAPPING_DUPLICATE_MIN_CHARS,
    OVERLAPPING_DUPLICATE_MIN_RATIO, OVERLAPPING_DUPLICATE_EDGE_SECONDS,
    OVERLAPPING_DUPLICATE_FUZZY_EDGE_SIMILARITY, remove_overlapping_duplicate_segments,
    apply_editorial_segment_rules, content_only, content_exact, display_length,
    balanced_partition_word_run,
)
from twobyteasr.recognition.asr import (
    load_qwen_asr_model, resolve_qwen_asr_local_source, build_qwen_asr_context, build_qwen_asr_chunks,
    call_qwen_asr_api, transcribe_qwen_reference, transcribe_firered_llm_reference, write_pcm16_wav,
    transcribe_firered_reference, resolve_qwen_aligner_local_source, selected_qwen_aligner_backend,
    align_qwen_transcript_segments, transcribe_qwen_aligner_reference, run_qwen_aligner_worker,
    aligner_tokens, summarize_aligner_payload, AlignerUnavailableError, NoRecognizedTextError,
    resolve_whisper_local_source, transcribe_whisper_reference, reference_chunks_to_timeline_tokens,
    resolve_funasr_local_source, funasr_timestamp_tokens, transcribe_funasr_reference,
    transcribe_paraformer_timeline, tokens_to_reference_chunks, transcribe_primary_reference,
    begin_local_asr_session, end_local_asr_session, local_asr_session_state, probe_firered_environment,
    probe_qwen_environment,
)
from twobyteasr.subtitle_rules.correction import (
    ASR_CONSENSUS_MIN_SIMILARITY, ASR_CONSENSUS_PROTECTED_PHRASES, MOSS_TERM_STABILITY_MIN_SEGMENTS,
    MOSS_TERM_STABILITY_MIN_CHARS, MOSS_TERM_STABILITY_MAX_CHARS, MOSS_DOMAIN_TERM_SUFFIXES,
    MOSS_TERM_STABILITY_STOPWORDS, GLOBAL_DOMAIN_TERM_SUFFIXES, split_boundary_cohesion_term,
    split_items_for_api, extract_json_object_text, parse_qwen_object, parse_qwen_json, levenshtein,
    phonetic_text, select_relevant_game_lexicon_terms, apply_title_profile_aliases,
    repair_with_user_glossary_terms, collect_stable_moss_term_candidates, collect_global_term_disputes,
    _public_https_url, verify_term_source_urls, discover_global_domain_term_mappings,
    apply_global_domain_term_mappings, asr_consensus_similarity, reference_consensus_edits,
    apply_reference_consensus_corrections, reference_differences_are_compatible,
    consensus_candidate_is_safe, build_asr_difference_hints, build_gacha_quantity_hints,
    build_gacha_term_hints, build_strong_reference_consensus_hint, hinted_quantity_change_is_supported,
    hinted_domain_term_change_is_supported, nearby_glossary_candidates, normalize_asr_supports,
    correction_is_safe, decompose_broad_edit, find_unique_patch_span, broad_consensus_support_count,
    apply_correction_edits, call_correction_api, boundary_overlap_length, trim_content_suffix,
    trim_content_prefix, repair_introduced_boundary_duplicates, apply_final_segment_boundary_dedup,
    filter_untrusted_polished_text, polish_subtitles,
)
from twobyteasr.subtitle_rules.segmentation import (
    INTERJECTION_MERGES, INTERJECTION_WORDS, merge_split_interjections, space_separate_interjections,
    merge_split_interjections_in_cues, SEMANTIC_RESTART_MARKERS, NOW_RESTART_LEFT_SUFFIXES,
    DANGLING_SHORT_FRAGMENTS, INCOMPLETE_BOUNDARY_SUFFIXES, LATIN_FOLLOWING_PREDICATES,
    AWKWARD_BOUNDARY_LEFT_SUFFIXES, AWKWARD_BOUNDARY_RIGHT_PREFIXES, AWKWARD_SHORT_DE_LEFT_MAX_CHARS,
    HANGING_ATTRIBUTE_LEFT_ENDINGS, HANGING_ATTRIBUTE_RIGHT_BLOCK_PREFIXES,
    SHORT_COMPLETION_RIGHT_MAX_CHARS, LEXICAL_LE_PREFIXES, SHORT_REACTION_TAILS,
    ALIGNMENT_CHINESE_DIGITS, individual_cue, segment_content_timeline,
    firered_pause_character_boundaries, firered_pause_character_gaps, _vad_silence_ratio,
    snap_internal_cue_boundaries, hard_break_character_offsets, source_segment_character_offsets,
    protected_source_boundary_offsets, text_boundary_hints, semantic_restart_boundary_offsets,
    refine_resegmented_texts, split_text_at_content_ranges, indexed_content_for_prompt,
    lexical_boundary_terms, lexical_forbidden_boundary_offsets, chinese_word_spans,
    looks_like_category_field_list, repair_segmenter_word_boundary_offsets,
    repair_compact_utterance_boundary_offsets, repair_dependent_prefix_boundary_offsets,
    repair_lexical_boundary_offsets, repair_incomplete_boundary_offsets,
    repair_latin_predicate_boundary_offsets, left_has_hanging_attribute, right_is_short_completion,
    should_merge_hanging_attribute, repair_hanging_attribute_boundary_offsets,
    repair_category_field_list_cues, merge_hanging_attribute_cues, starts_with_dependent_le,
    semantically_awkward_boundary, repair_dependent_particle_boundary_offsets,
    texts_from_boundary_offsets, snap_boundaries_away_from_word_interiors,
    segmenter_forbidden_boundary_offsets, repair_mid_word_adjacent_cues, locally_repair_resegmented_cue,
    cues_from_resegmented_texts, fallback_group, call_grouping_api, merge_same_speaker_dangling_cues,
    merge_isolated_two_character_cues, resolve_isolated_single_character_cues,
    validate_editorial_cue_result, apply_isolated_single_character_rules_safely,
    merge_consecutive_short_repeated_cues, group_subtitles, firered_token_start,
    arabic_number_for_alignment, boundary_alignment_content, boundary_alignment_units,
)
from twobyteasr.subtitle_rules.timing import (
    normalize_cue_times, repair_overlong_cues_from_source, build_local_source_cues,
    snap_cue_starts_to_vad_onsets, extend_cue_tails_by_speaker, bridge_short_display_gaps,
    lock_cue_endpoints_to_frames, relock_display_timing, firered_anchor_coverage, collect_review_items,
)
from twobyteasr.subtitle_rules.output import (
    format_review_time, print_review_summary, add_safe_punctuation, final_text_conservation_differences,
    validate_final_cues, format_srt_time, render_txt, render_srt, build_single_lane_cues,
    build_review_track_cues, _safe_existing_track_paths, write_all_outputs_transactional,
)
from twobyteasr.recognition.speakers import (
    host_voiceprint_status_summary,
    load_host_voiceprint_registry,
)

def run_startup_self_test():
    """Run the startup guards against this facade's current settings/state."""
    from twobyteasr.recognition.startup_selftest import run_startup_self_test as run_checks
    return run_checks(sys.modules[__name__])
