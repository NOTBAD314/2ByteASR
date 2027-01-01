"""Initial desktop settings and paths shared by recognition workers and the compatibility API.

Mutable per-task choices still come from run_context and the caller's settings snapshot.
"""
import os
from pathlib import Path

from ..runtime_paths import pipeline_script_root


def _initial_settings():
    from ..app.recognition_entry import settings_for_runtime
    from ..storage.settings import load_runtime_settings
    return settings_for_runtime(load_runtime_settings)


RUNTIME_SETTINGS, RUNTIME_SETTINGS_PATH, RUNTIME_SETTINGS_WARNINGS = _initial_settings()
SCRIPT_DIR = str(pipeline_script_root(Path(__file__).parents[2] / "subtitle_core.py"))

PRIMARY_ASR_BACKEND = RUNTIME_SETTINGS["models"].get("primary_asr_backend", "moss")
QWEN_ASR_BACKEND = RUNTIME_SETTINGS["models"]["qwen_asr_backend"]
QWEN_ASR_MODEL = RUNTIME_SETTINGS["models"]["qwen_asr_model"]
QWEN_ASR_API_MODEL = RUNTIME_SETTINGS["models"]["qwen_asr_api_model"]
QWEN_ASR_API_URL = RUNTIME_SETTINGS["models"]["qwen_asr_api_url"]
FIRERED_ASR_BACKEND = RUNTIME_SETTINGS["models"]["firered_asr_backend"]

LLM_MODEL = RUNTIME_SETTINGS["models"]["polish_model"]
POLISH_LLM_BASE_URL_DEFAULT = RUNTIME_SETTINGS["models"]["polish_base_url"]

# 断句/断句校验可使用独立云端模型；校对仍用上面的 LLM_MODEL。
GROUP_LLM_MODEL = RUNTIME_SETTINGS["models"]["group_model"]
GROUP_LLM_BASE_URL_DEFAULT = RUNTIME_SETTINGS["models"]["group_base_url"]

SHOW_SPEAKER_LABELS_IN_SRT = RUNTIME_SETTINGS["switches"]["show_speaker_labels_in_srt"]

GLOSSARY_PATH = os.path.join(SCRIPT_DIR, "glossary.txt")

GAME_PROFILES_PATH = os.path.join(SCRIPT_DIR, "game_profiles.json")

PROFILE_HISTORY_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", SCRIPT_DIR),
    "2ByteASR",
    "content_profiles.json",
)

LEARNED_TERMS_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", SCRIPT_DIR),
    "2ByteASR",
    "learned_game_terms.json",
)

HOST_VOICEPRINT_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", SCRIPT_DIR),
    "2ByteASR",
    "host_voiceprints",
)

HOST_VOICEPRINT_REGISTRY_PATH = os.path.join(HOST_VOICEPRINT_DIR, "registry.json")

RUN_LOG_ROOT = os.path.join(
    os.environ.get("LOCALAPPDATA", SCRIPT_DIR),
    "2ByteASR",
    "logs",
)

FIRERED_SOURCE_DIR = os.path.join(SCRIPT_DIR, "third_party", "FireRedASR2S")


def _resolve_firered_model_dir() -> str:
    try:
        from twobyteasr.runtime_paths import resolve_model_dir

        return str(resolve_model_dir("FireRedASR2-AED"))
    except Exception:
        return os.path.join(SCRIPT_DIR, "models", "FireRedASR2-AED")


FIRERED_MODEL_DIR = _resolve_firered_model_dir()

PARALLEL_CLOUD_BATCHES = RUNTIME_SETTINGS["performance"]["parallel_cloud_batches"]

CLOUD_BATCH_WORKERS = max(1, min(8, int(RUNTIME_SETTINGS["performance"]["cloud_batch_workers"])))

PARALLEL_CPU_VAD = RUNTIME_SETTINGS["performance"]["parallel_cpu_vad"]

MOSS_PARALLEL_WORKERS = max(
    1, min(2, int(RUNTIME_SETTINGS["performance"]["moss_parallel_workers"]))
)

MOSS_PARALLEL_MIN_VRAM_GB = float(
    RUNTIME_SETTINGS["performance"]["moss_parallel_min_vram_gb"]
)

PARALLEL_GPU_ASR = RUNTIME_SETTINGS["performance"]["parallel_gpu_asr"]

PARALLEL_GPU_ASR_MIN_VRAM_GB = float(
    RUNTIME_SETTINGS["performance"]["parallel_gpu_asr_min_vram_gb"]
)

USE_FIRERED_BOUNDARY_REFINEMENT = (
    RUNTIME_SETTINGS["switches"]["enable_firered_boundary_refinement"]
    and FIRERED_ASR_BACKEND != "off"
)

# Qwen3-ASR 只提供复核文字证据；主时间骨架由 FireRed-AED/FireRedVAD 负责。
USE_QWEN_ASR_REFERENCE = (
    RUNTIME_SETTINGS["switches"]["enable_qwen_asr_reference"]
    and QWEN_ASR_BACKEND != "off"
)

QWEN_ASR_BATCH_SIZE = max(
    1, min(12, int(RUNTIME_SETTINGS["performance"]["qwen_asr_batch_size"]))
)

# 中间结果写入 LocalAppData，不在素材目录额外生成文件。
CACHE_ROOT = os.path.join(
    os.environ.get("LOCALAPPDATA", SCRIPT_DIR),
    "2ByteASR",
    "cache",
)
