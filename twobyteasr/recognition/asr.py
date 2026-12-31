"""asr stage implementation extracted from subtitle_core."""

import base64
import copy
import atexit
import ast
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# The core owns runtime configuration; these imports preserve the existing public contract.
from subtitle_core import *  # noqa: F401,F403
from twobyteasr.recognition.run_context import get_runtime_context
from twobyteasr.recognition.service import CancelledError
from twobyteasr.system.gpu_room import for_models, wanted
from twobyteasr.system.processes import (
    popen_hidden_subprocess,
    python_utf8_command,
    sanitized_child_environment,
    stop_process_tree,
)
from twobyteasr.recognition.asr_schema import (
    ASR_RESULT_SCHEMA_VERSION,
    canonical_result_from_segments,
    funasr_single_row,
    normalize_firered_worker_result,
    schema_shape,
    worker_windows,
)

__all__ = [
    'load_qwen_asr_model',
    'resolve_qwen_asr_local_source',
    'build_qwen_asr_context',
    'build_qwen_asr_chunks',
    'call_qwen_asr_api',
    'transcribe_qwen_reference',
    'transcribe_firered_llm_reference',
    'write_pcm16_wav',
    'transcribe_firered_reference',
    'resolve_qwen_aligner_local_source',
    'selected_qwen_aligner_backend',
    'align_qwen_transcript_segments',
    'transcribe_qwen_aligner_reference',
    'run_qwen_aligner_worker',
    'aligner_tokens',
    'summarize_aligner_payload',
    'AlignerUnavailableError',
    'NoRecognizedTextError',
    'resolve_whisper_local_source',
    'transcribe_whisper_reference',
    'reference_chunks_to_timeline_tokens',
    'resolve_funasr_local_source',
    'funasr_timestamp_tokens',
    'transcribe_funasr_reference',
    'transcribe_paraformer_timeline',
    'tokens_to_reference_chunks',
    'transcribe_primary_reference',
    'begin_local_asr_session',
    'end_local_asr_session',
    'local_asr_session_state',
    'probe_firered_environment',
    'probe_qwen_environment',
]


_SESSION_LOCK = threading.RLock()
_SESSION_ENABLED = False
_SESSION_PERSISTENT = False
_SESSION_QWEN_MODEL = None
_SESSION_FUNASR_MODELS = {}
_SESSION_STATS = {
    "cold_loads": {},
    "warm_reuses": {},
    "last_cold_load_seconds": {},
}
# 保护 torch.cuda.is_bf16_supported 的临时替换（FireRed 需要强制 FP16），
# 防止与 Qwen 的 dtype 决策并发读取时出现 patch/恢复次序颠倒的残留状态。
_TORCH_PATCH_LOCK = threading.RLock()


def _legacy_runtime_value(name, fallback=None):
    """Read mutable settings from the facade instead of the import-time star copy."""
    import subtitle_core

    return getattr(subtitle_core, name, fallback)


def _cuda_runtime_ready():
    """Require an executable CUDA kernel, not merely a visible driver.

    ``torch.cuda.is_available()`` is true for an RTX 50 GPU paired with some
    older wheels even though the first kernel fails. Hardware probing happens
    in a short-lived child process so this process also does not poison the
    CUDA context when a CPU-capable backend can continue safely.
    """
    from twobyteasr.system.hardware import detect_cuda_runtime, ready_torch_probe

    # The probe is reused for the session only after it passed (same
    # interpreter and packages), so CPU fallback still sees a fresh probe.
    return detect_cuda_runtime(ready_torch_probe()).ready


def _model_runtime_probe(*, model_id, runtime, model_path, source_path="", import_name=""):
    """Probe the interpreter that will execute a local model.

    This is deliberately a child-process check: importing Torch in the GUI can
    pin DLLs and, more importantly, would prove only the GUI environment rather
    than the interpreter selected for the model.
    """
    runtime = str(runtime or "")
    model_path = str(model_path or "")
    source_path = str(source_path or "")
    if runtime:
        runtime = os.path.abspath(runtime)
    if model_path:
        model_path = os.path.abspath(model_path)
    if source_path:
        source_path = os.path.abspath(source_path)
    details = {
        "model_id": str(model_id),
        "python_executable": runtime,
        "model_path": model_path,
        "entrypoint": source_path,
        "cuda_available": False,
        "gpu_name": "",
        "torch_version": "",
        "torch_cuda_version": "",
        "stdout": "",
        "stderr": "",
        "ready": False,
        "error": "",
    }
    parent_sys_path = [str(item) for item in sys.path]
    parent_sys_path_hash = hashlib.sha256(
        json.dumps(parent_sys_path, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    parent_cwd = os.getcwd()
    details.update({
        "parent_sys_path_hash_before": parent_sys_path_hash,
        "parent_cwd_before": parent_cwd,
    })
    if not runtime or not os.path.isfile(runtime):
        details["error"] = "python_executable_missing"
        return details
    if not model_path or not os.path.isdir(model_path):
        details["error"] = "model_path_missing"
        return details
    from twobyteasr.system.environment import _stat_identity, reuse_ready_probe, runtime_identity

    # Same interpreter, packages, model folder and source: same answer for the
    # session (each probe imports torch, 4-6 s per model per recognition).
    key = ("model_runtime", str(model_id), str(import_name or ""), runtime_identity(runtime),
           model_path, _stat_identity(model_path), source_path,
           _stat_identity(source_path) if source_path else None,
           os.environ.get("CUDA_VISIBLE_DEVICES", ""))
    result, reused = reuse_ready_probe(
        key, lambda: _spawn_model_runtime_probe(details, runtime, source_path, import_name),
        lambda value: bool(value.get("ready")))
    if reused:
        result["probe_reused"] = True
    return result


def _spawn_model_runtime_probe(details, runtime, source_path, import_name):
    probe_cwd = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[2]
    )
    import_statement = f"import {import_name}" if import_name else "pass"
    if import_name == "qwen_asr" and sys.platform == "win32":
        # Match the real workers: prepare nagisa/DyNet before Qwen imports it.
        # App sources follow this managed runtime's site-packages; the frozen
        # GUI bundle must not shadow its Torch/Python extension dependencies.
        import_statement = (
            f"sys.path.append({str(probe_cwd)!r}); "
            "from twobyteasr.recognition.qwen_runtime_compat import prepare_qwen_import; "
            "prepare_qwen_import(); import qwen_asr"
        )
    script = r'''
import json, sys
result = {"imports": [], "cuda_available": False, "gpu_name": "", "torch_version": "", "torch_cuda_version": "", "error": ""}
try:
    import torch
    result["imports"].append("torch")
    result["torch_version"] = str(getattr(torch, "__version__", ""))
    result["torch_cuda_version"] = str(getattr(torch.version, "cuda", "") or "")
    result["cuda_available"] = bool(torch.cuda.is_available())
    if result["cuda_available"]:
        result["gpu_name"] = str(torch.cuda.get_device_name(0))
    mps = getattr(torch.backends, "mps", None)
    result["platform"] = sys.platform
    result["mps_available"] = bool(sys.platform == "darwin" and mps is not None and mps.is_available())
except Exception as exc:
    result["error"] = f"torch:{type(exc).__name__}: {exc}"
try:
    __IMPORT_NAME__
    result["imports"].append("__IMPORT_LABEL__")
except Exception as exc:
    result["error"] = (result["error"] + "; " if result["error"] else "") + f"import:{type(exc).__name__}: {exc}"
print("__2BYTEASR_MODEL_PROBE__" + json.dumps(result, ensure_ascii=False))
'''.replace("import json, sys\n", "import json, sys\n" + (f"sys.path.insert(0, {source_path!r})\n" if source_path else "")).replace("__IMPORT_NAME__", import_statement).replace("__IMPORT_LABEL__", import_name or "none")
    env = sanitized_child_environment()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        from twobyteasr.system.processes import python_utf8_command

        completed = subprocess.run(
            python_utf8_command([runtime, "-I", "-c", script]),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
            cwd=str(probe_cwd),
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        details["probe_cwd"] = str(probe_cwd)
        details["parent_sys_path_hash_after"] = hashlib.sha256(
            json.dumps(
                [str(item) for item in sys.path],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        details["parent_cwd_after"] = os.getcwd()
        details["stdout"] = (completed.stdout or "")[-4000:]
        details["stderr"] = (completed.stderr or "")[-4000:]
        for line in reversed((completed.stdout or "").splitlines()):
            if line.startswith("__2BYTEASR_MODEL_PROBE__"):
                payload = json.loads(line.split("__2BYTEASR_MODEL_PROBE__", 1)[1])
                details.update({
                    "cuda_available": bool(payload.get("cuda_available")),
                    "gpu_name": str(payload.get("gpu_name") or ""),
                    "torch_version": str(payload.get("torch_version") or ""),
                    "torch_cuda_version": str(payload.get("torch_cuda_version") or ""),
                    "mps_available": bool(payload.get("mps_available")),
                    "platform": str(payload.get("platform") or ""),
                })
                details["error"] = str(payload.get("error") or "")
                break
        else:
            details["error"] = details["stderr"] or "model_probe_no_result"
        # 2026-10-14: on a Mac FireRed runs on the Apple GPU (MPS), or the CPU when PyTorch
        # cannot use it (the worker picks); there is no CUDA to require there.
        device_ok = details["cuda_available"] or (
            details.get("model_id") == "firered" and details.get("platform") == "darwin")
        details["ready"] = bool(completed.returncode == 0 and not details["error"] and device_ok)
    except Exception as exc:
        details["error"] = f"{type(exc).__name__}: {exc}"
    return details


from ..system.runtime_registry import main_worker_python as _main_worker_python


def check_selected_worker_dependencies(legacy):
    """Selected ASR packages belong to the actual model worker, not the GUI."""
    selected = {str(legacy.PRIMARY_ASR_BACKEND), str(legacy.QWEN_ASR_BACKEND),
                str(legacy.FIRERED_ASR_BACKEND)}
    packages = {}
    if selected & {'qwen_local', 'local', 'qwen_aligner', 'qwen_ultra_aligner', 'qwen_ultra_head'}:
        # 'local' is Qwen only in the review slot; timeline 'local' is FireRed.
        if (legacy.PRIMARY_ASR_BACKEND == 'qwen_local' or legacy.QWEN_ASR_BACKEND == 'local'
                or legacy.FIRERED_ASR_BACKEND in {'qwen_aligner', 'qwen_ultra_aligner', 'qwen_ultra_head'}):
            packages['qwen-asr'] = 'qwen_asr'
    if 'whisper_turbo' in selected:
        packages['transformers'] = 'transformers'
    if selected & {'sensevoice', 'funasr_nano', 'paraformer'}:
        packages['funasr'] = 'funasr'
    if packages:
        from ..system.environment import check_worker_dependencies
        return check_worker_dependencies('main', _main_worker_python(), packages)


def probe_firered_environment(runtime="", model_path="", source_path=""):
    """Return executable FireRed-AED runtime evidence for audited events."""
    if not runtime:
        from twobyteasr.system.runtime_registry import resolve_runtime_python
        runtime = _main_worker_python()
    if not model_path:
        from twobyteasr.runtime_paths import resolve_model_dir
        model_path = str(resolve_model_dir("FireRedASR2-AED"))
    source_path = source_path or FIRERED_SOURCE_DIR
    return _model_runtime_probe(
        model_id="firered", runtime=runtime, model_path=model_path,
        source_path=source_path, import_name="fireredasr2s.fireredasr2",
    )


def probe_qwen_environment(runtime="", model_path=""):
    """Return executable Qwen3-ASR runtime evidence for audited events."""
    if not runtime:
        from twobyteasr.system.runtime_registry import resolve_runtime_python
        runtime = _main_worker_python()
    if not model_path:
        model_path = resolve_qwen_asr_local_source()
    return _model_runtime_probe(
        model_id="qwen3-asr", runtime=runtime, model_path=model_path,
        import_name="qwen_asr",
    )


def _cuda_bf16_supported():
    """读取 torch 的 bf16 支持标志，与 FireRed 的临时替换互斥。"""
    import torch

    with _TORCH_PATCH_LOCK:
        return torch.cuda.is_bf16_supported()


def _raise_if_queue_cancelled():
    """让取消在长推理循环内尽快生效（GUI 取消令牌；无令牌时为空操作）。"""
    token = get_runtime_context().cancellation_token
    if token is not None and token.is_cancelled:
        raise CancelledError("任务已取消。")


def begin_local_asr_session(*, persistent=False):
    """Keep reusable local models alive for a queue or the Studio process.

    ``persistent`` is reserved for Studio recognition.  It prevents a second
    analysis/final pass from paying the model materialisation cost again; the
    process-exit hook remains the authoritative release boundary.
    """
    global _SESSION_ENABLED, _SESSION_PERSISTENT
    with _SESSION_LOCK:
        _SESSION_ENABLED = True
        _SESSION_PERSISTENT = bool(_SESSION_PERSISTENT or persistent)


def end_local_asr_session(*, force=False):
    """Release queue-owned models, unless Studio owns a persistent session."""
    global _SESSION_ENABLED, _SESSION_PERSISTENT, _SESSION_QWEN_MODEL
    with _SESSION_LOCK:
        if _SESSION_PERSISTENT and not force:
            return
        model = _SESSION_QWEN_MODEL
        funasr_models = list(_SESSION_FUNASR_MODELS.values())
        _SESSION_QWEN_MODEL = None
        _SESSION_FUNASR_MODELS.clear()
        _SESSION_ENABLED = False
        _SESSION_PERSISTENT = False
    if model is None and not funasr_models:
        return
    if model is not None:
        del model
    funasr_models.clear()
    import gc

    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    print("   [模型会话] 已释放 Studio/队列复用的本地 ASR 模型。")


def local_asr_session_state():
    """Return JSON-friendly evidence for cold-load and warm-reuse acceptance."""
    with _SESSION_LOCK:
        return {
            "enabled": bool(_SESSION_ENABLED),
            "persistent": bool(_SESSION_PERSISTENT),
            "models": [
                *(["qwen3-asr"] if _SESSION_QWEN_MODEL is not None else []),
                *sorted(_SESSION_FUNASR_MODELS),
            ],
            "cold_loads": dict(_SESSION_STATS["cold_loads"]),
            "warm_reuses": dict(_SESSION_STATS["warm_reuses"]),
            "last_cold_load_seconds": dict(_SESSION_STATS["last_cold_load_seconds"]),
        }


def _record_session_model_load(model_key, elapsed_seconds):
    with _SESSION_LOCK:
        bucket = _SESSION_STATS["cold_loads"]
        bucket[model_key] = int(bucket.get(model_key, 0)) + 1
        _SESSION_STATS["last_cold_load_seconds"][model_key] = round(
            float(elapsed_seconds), 3
        )


def _record_session_model_reuse(model_key):
    with _SESSION_LOCK:
        bucket = _SESSION_STATS["warm_reuses"]
        bucket[model_key] = int(bucket.get(model_key, 0)) + 1


def _reuse_or_remember_qwen_model(model):
    global _SESSION_QWEN_MODEL
    with _SESSION_LOCK:
        if _SESSION_ENABLED:
            _SESSION_QWEN_MODEL = model
    return model


def _session_qwen_model():
    with _SESSION_LOCK:
        if _SESSION_ENABLED and _SESSION_QWEN_MODEL is not None:
            _record_session_model_reuse("qwen3-asr")
            print("   [模型复用] 沿用本批已加载的 Qwen3-ASR。")
            return _SESSION_QWEN_MODEL
    return None


def _qwen_model_is_session_owned(model):
    with _SESSION_LOCK:
        return _SESSION_ENABLED and model is _SESSION_QWEN_MODEL


def _session_funasr_model(model_key):
    with _SESSION_LOCK:
        cached = _SESSION_FUNASR_MODELS.get(str(model_key)) if _SESSION_ENABLED else None
        if cached is not None:
            _record_session_model_reuse(str(model_key))
            print(f"   [模型复用] 沿用 Studio 已加载的 {model_key}。")
        return cached


def _reuse_or_remember_funasr_model(model_key, model_and_device):
    with _SESSION_LOCK:
        if _SESSION_ENABLED:
            _SESSION_FUNASR_MODELS[str(model_key)] = model_and_device
    return model_and_device


def _funasr_model_is_session_owned(model_key, model):
    with _SESSION_LOCK:
        cached = _SESSION_FUNASR_MODELS.get(str(model_key))
        return bool(_SESSION_ENABLED and cached is not None and cached[0] is model)

def load_qwen_asr_model():
    """只加载依赖锁指定且通过完整性校验的本地 Qwen3-ASR。"""
    import torch
    from .qwen_runtime_compat import prepare_qwen_import
    prepare_qwen_import()
    from qwen_asr import Qwen3ASRModel
    from twobyteasr.model_integrity import verify_model_files

    if not _cuda_runtime_ready():
        raise RuntimeError("Qwen3-ASR requires a usable CUDA runtime")
    reused = _session_qwen_model()
    if reused is not None:
        return reused

    dtype = torch.bfloat16 if _cuda_bf16_supported() else torch.float16
    model_kwargs = {
        "dtype": dtype,
        "device_map": "cuda:0",
        "max_inference_batch_size": QWEN_ASR_BATCH_SIZE,
        "max_new_tokens": QWEN_ASR_MAX_NEW_TOKENS,
    }
    errors = []
    local_source = resolve_qwen_asr_local_source()
    if local_source:
        print(f"   Qwen3-ASR 本地模型：{local_source}")
        try:
            verify_model_files("qwen_asr", local_source)
            load_started = time.perf_counter()
            model = Qwen3ASRModel.from_pretrained(
                local_source,
                local_files_only=True,
                **model_kwargs,
            )
            _record_session_model_load(
                "qwen3-asr", time.perf_counter() - load_started
            )
            return _reuse_or_remember_qwen_model(model)
        except Exception as exc:
            errors.append(f"本地目录: {exc}")
            print("   Qwen3-ASR 本地目录不可用或完整性校验失败。")

    if not local_source:
        errors.append("本地模型: 未找到完整的固定版本")
        print("   Qwen3-ASR 本地模型不完整；请重新运行 download_models.bat。")

    raise RuntimeError(
        "Qwen3-ASR model load failed: " + ("; ".join(errors) or "unknown error")
    )


def resolve_qwen_asr_local_source():
    """返回完整的项目内模型目录，不选取未固定版本的用户缓存。"""
    env_dir = os.environ.get("2BYTEASR_QWEN3_ASR_DIR", "").strip()
    candidates = []
    if env_dir:
        candidates.append(os.path.expanduser(env_dir))
    from twobyteasr.runtime_paths import iter_model_dir_candidates

    candidates.extend(str(path) for path in iter_model_dir_candidates("Qwen3-ASR-1.7B"))
    candidates.extend(
        [
            os.path.join(SCRIPT_DIR, "models", "Qwen3-ASR-1.7B"),
            os.path.join(SCRIPT_DIR, "models", "Qwen", "Qwen3-ASR-1.7B"),
        ]
    )
    seen = set()
    for candidate in candidates:
        normalized = os.path.normcase(os.path.abspath(candidate))
        if normalized in seen:
            continue
        seen.add(normalized)
        if os.path.isfile(os.path.join(candidate, "config.json")):
            return candidate
    return ""


def selected_qwen_aligner_backend():
    """The alignment profile this run uses, e.g. canonical ``qwen_aligner`` + ``ultra-v5`` -> ``qwen_ultra_aligner``.

    ``firered_asr_backend`` alone is not enough: since the 2026-11-14 upgrade Ultra
    is stored as ``qwen_aligner`` with ``qwen_alignment_profile='ultra-v5'``.
    Anything that picks the model directory, lock entry or Local Head must use
    this value so all three agree (2026-11-17: the preflight hashed the Ultra
    weights against the official 0.6B lock entry and refused every Ultra task).
    """
    from .alignment_backend import selected_backend
    settings = get_runtime_context().asr_settings_snapshot or _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
    return selected_backend(settings)


def resolve_qwen_aligner_local_source():
    """The selected profile has its own directory and override; no weight aliasing."""
    from .alignment_backend import model_directory
    return model_directory(selected_qwen_aligner_backend())


def align_qwen_transcript_segments(aligner, audio, transcript_segments, *, sampling_rate=16000, batch_size=4):
    """Align MOSS text inside its rough spans and return pipeline-compatible word tokens."""
    jobs = []
    for row in transcript_segments or ():
        start = max(0.0, float(row.get("start", 0.0)))
        end = max(start, float(row.get("end", start)))
        text = clean_subtitle_text(row.get("text", ""))
        left = max(0, int(round(start * sampling_rate)))
        right = min(len(audio), int(round(end * sampling_rate)))
        if right - left < int(0.18 * sampling_rate) or not content_only(text):
            continue
        jobs.append((start, (audio[left:right], sampling_rate), text))

    tokens = []
    for offset in range(0, len(jobs), max(1, int(batch_size))):
        _raise_if_queue_cancelled()
        batch = jobs[offset : offset + max(1, int(batch_size))]
        results = aligner.align(
            audio=[item[1] for item in batch],
            text=[item[2] for item in batch],
            language=["Chinese"] * len(batch),
        )
        for (base_start, _piece, _text), result in zip(batch, results):
            for item in result:
                token_text = clean_subtitle_text(item.text)
                start = base_start + max(0.0, float(item.start_time))
                end = base_start + max(float(item.start_time), float(item.end_time))
                if content_only(token_text) and end > start:
                    tokens.append(
                        {
                            "text": token_text,
                            "start": round(start, 3),
                            "end": round(end, 3),
                            "confidence": 0.90,
                            "source": "qwen-forced-aligner",
                        }
                    )
    return sorted(tokens, key=lambda item: (item["start"], item["end"]))


class AlignerUnavailableError(RuntimeError):
    """The forced aligner is not installed; never replaced by a proportional estimate."""


_COMMIT_LIMIT_MARKERS = ("os error 1455", "winerror 1455", "paging file is too small", "页面文件太小")


def _size_mb(match):
    return float(match.group(1)) * (1024 if match.group(2).lower() == "gib" else 1) if match else None


def windows_commit_limit_error(text):
    """Windows ran out of commit (RAM plus page file) while loading: ERROR_COMMITMENT_LIMIT, 1455 (2026-10-15).

    At the commit limit GPU allocations fail too and read "CUDA out of memory"
    (or a library's ``*_ALLOC_FAILED``, e.g. cuBLAS creating its handle) while
    most of the VRAM is free. A worker's failed event that carries its
    own free-VRAM reading (``free_vram_mb``) is judged by it: free memory well
    above the failed request means the limit was commit, not VRAM.
    """
    lowered = str(text or "").lower()
    if any(marker in lowered for marker in _COMMIT_LIMIT_MARKERS):
        return True
    for line in str(text or "").splitlines():
        tag, _, body = line.partition(" ")
        if (not tag.startswith("[2BYTEASR_") or '"free_vram_mb"' not in body
                or not any(marker in body.lower() for marker in ("out of memory", "alloc_failed"))):
            continue
        try:
            event = json.loads(body)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        detail = str(event.get("detail") or "")
        free = _size_mb(re.search(r"of which ([\d.]+) (GiB|MiB) is free", detail)) or float(event.get("free_vram_mb") or 0)
        wanted = _size_mb(re.search(r"Tried to allocate ([\d.]+) (GiB|MiB)", detail))
        if free >= (wanted + 1024 if wanted is not None else 2048):
            return True
    return False


ALIGNER_WINDOW_PAD_MS = 300
ALIGNER_PROTOCOL = "qwen-aligner-units-v1"


def run_qwen_aligner_worker(audio, jobs, *, passes=("word", "char"), batch_size=8, engine=None):
    from .alignment_audio import bounded_jobs
    jobs=bounded_jobs(jobs)
    from .alignment_items import rejection
    rejected={str(j['id']):rejection(j) for j in jobs if rejection(j)}
    if rejected:
        valid=[j for j in jobs if str(j['id']) not in rejected]
        if valid:
            payload=run_qwen_aligner_worker(audio,valid,passes=passes,batch_size=batch_size,engine=engine)
        else:
            from .alignment_backend import profile
            declared=profile()
            payload=dict(declared,alignment_identity=declared,results=[],execution_skipped='parent_identity_rejected',
                         load_ms=0.,inference_ms=0.,base_forward_attempts=0,model_load_count=0)
        by_id={str(r['id']):r for r in payload['results']}
        for j in jobs:
            if str(j['id']) in rejected:
                by_id[str(j['id'])]=dict(id=str(j['id']),text=j['text'],language=j['language'],
                    window_start_ms=j['window_start_ms'],window_end_ms=j['window_end_ms'],status='parent_mapping_required',
                    failure_reason=rejected[str(j['id'])],segments=[],word_units=[],char_units=[],
                    declared_parent_ids=j.get('parent_ids'),model_executed=False)
        payload['results']=[by_id[str(j['id'])] for j in jobs]
        payload['parent_rejections']=len(rejected)
        return payload
    from .run_context import get_runtime_context
    context = get_runtime_context()
    backend = str(((context.asr_settings_snapshot or {}).get('models') or {}).get('firered_asr_backend'))
    def execute(missing):
        from ..system.task_resources import LOCAL_ALIGNMENT_GATE
        if backend=='mfa_aligner' and engine!='qwen3':
            return _run_qwen_aligner_worker_once(audio,missing,passes=passes,batch_size=batch_size,engine=engine)
        with LOCAL_ALIGNMENT_GATE.lease(_raise_if_queue_cancelled):
            return _run_qwen_aligner_worker_once(audio,missing,passes=passes,batch_size=batch_size,engine=engine)
    # MFA and Cohere keep their own checkpoints (their own identity), inside their adapters.
    if not context.alignment_checkpoint_dir or backend=='mlx_qwen_aligner' or (backend in {'mfa_aligner','cohere_aligner','cohere_aligner_nano'} and engine!='qwen3'):
        return execute(jobs)
    from .alignment_backend import request_identity, selected_backend
    from .alignment_checkpoints import run_cached
    settings = context.asr_settings_snapshot or _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
    identity = request_identity(selected_backend(settings), _main_worker_python(), passes=passes, batch_size=batch_size)
    return run_cached(audio, jobs, identity=identity, runner=execute, check=_raise_if_queue_cancelled)


def _run_qwen_aligner_worker_once(audio, jobs, *, passes=("word", "char"), batch_size=8, engine=None):
    """Run ``qwen_aligner_worker.py`` in the main managed runtime and validate its receipt.

    ``jobs`` are ``{id, window_start_ms, window_end_ms, text, language}`` on the
    clock of ``audio`` (task PCM). The GUI process never imports torch.
    ``engine="qwen3"`` keeps Qwen3 (or MLX) even when MFA is the selected
    timeline: the second opinion of ``boundary_grades`` (2026-10-22).
    """
    import numpy as np
    from .run_context import get_runtime_context
    task_settings = get_runtime_context().asr_settings_snapshot or _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
    if str(((task_settings or {}).get("models") or {}).get("firered_asr_backend")) == "mlx_qwen_aligner":
        # Apple Silicon: the same aligner and receipts through the MLX runtime.
        from .mlx_backend import MlxUnavailableError, run_aligner
        try:
            return run_aligner(audio, jobs, passes=passes, batch_size=batch_size)
        except MlxUnavailableError as exc:
            raise AlignerUnavailableError(str(exc)) from exc
    if str(((task_settings or {}).get("models") or {}).get("firered_asr_backend")) == "mfa_aligner" and engine != "qwen3":
        from . import mfa_aligner
        if mfa_aligner.handles(jobs):
            # 2026-10-19: experimental Montreal Forced Aligner for Chinese and
            # Japanese, same rows; other languages fall through to Qwen3.
            try:
                return mfa_aligner.run_aligner(audio, jobs, passes=passes, batch_size=batch_size)
            except mfa_aligner.MfaUnavailableError as exc:
                raise AlignerUnavailableError(str(exc)) from exc
    cohere_timeline = str(((task_settings or {}).get("models") or {}).get("firered_asr_backend"))
    if cohere_timeline in {"cohere_aligner", "cohere_aligner_nano"} and engine != "qwen3":
        from . import cohere_backend
        if cohere_backend.handles(jobs):
            # 2026-12-08: Cohere Transcribe 2 times Japanese text with its own
            # alignment heads, same rows; other languages fall through to Qwen3.
            try:
                return cohere_backend.run_aligner(audio, jobs, backend=cohere_timeline)
            except cohere_backend.CohereUnavailableError as exc:
                raise AlignerUnavailableError(str(exc)) from exc
    model_path = resolve_qwen_aligner_local_source()
    if not model_path:
        raise AlignerUnavailableError(
            "所选 Qwen3 对齐模型未安装。请在模型工坊下载并验证对应的官方版或 Ultra；不会代用另一套权重。")
    runtime = _main_worker_python()
    worker = os.path.join(os.path.abspath(SCRIPT_DIR), "qwen_aligner_worker.py")
    if not os.path.isfile(runtime) or not os.path.isfile(worker):
        raise RuntimeError(f"Qwen3-ForcedAligner worker runtime missing: python={runtime}, worker={worker}")
    policy = {"version": ALIGNER_PROTOCOL, "audio_format": "float32-mono-npy-v1", "sample_rate": AUDIO_SAMPLE_RATE,
              "batch_size": max(1, min(16, int(batch_size))), "passes": list(passes)}
    from .alignment_backend import request_identity, selected_backend, head_directory
    selected = selected_backend(task_settings)
    identity = request_identity(selected, runtime, passes=passes, batch_size=batch_size)
    policy['alignment_identity'] = identity
    head_path = head_directory() if selected == 'qwen_ultra_head' else ''
    if selected == 'qwen_ultra_head' and not head_path:
        raise AlignerUnavailableError('Ultra Local Head 尚未配置，请在模型工坊准备可选 head 或选择 Ultra 基础版。')
    jobs = [dict(job, id=str(job["id"])) for job in jobs]
    from .alignment_audio import alignment_scratch
    with alignment_scratch() as temp_dir:
        from .alignment_audio import prepare_audio
        audio_spec = prepare_audio(audio, temp_dir, check=_raise_if_queue_cancelled,jobs=jobs)
        hashes = audio_spec['window_hashes']
        for job in jobs:
            job.setdefault('material_id', audio_spec.get('audio_clock_identity') or 'pcm-window:' + hashes[str(job['id'])])
        from .alignment_items import bind_jobs
        jobs=bind_jobs(jobs,audio_spec)
        digest = audio_spec['sha256']
        manifest = os.path.join(temp_dir, "manifest.json")
        output = os.path.join(temp_dir, "results.json")
        Path(manifest).write_text(json.dumps({"policy": policy, "jobs": jobs, "audio": audio_spec}, ensure_ascii=False), encoding="utf-8")
        command = python_utf8_command([runtime, "-I", worker, "--manifest", manifest, "--output", output,
                                      "--model-dir", model_path])
        if head_path:
            command += ['--head-dir', head_path]
        from .alignment_backend import official_compat_directory
        compat_path=official_compat_directory() if identity.get('compatibility') else ''
        if compat_path:command += ['--compat-dir',compat_path]
        if get_runtime_context().alignment_checkpoint_dir:
            from .resident_aligner import run_resident
            payload = run_resident(command, manifest, output, check=_raise_if_queue_cancelled)
        else:
            # Readiness and one-shot Studio calls use the same owned IPC,
            # without retaining a GPU model beyond this request.
            from .resident_aligner import ResidentAligner
            session = ResidentAligner()
            try:
                payload = session.run(command, manifest, output, check=_raise_if_queue_cancelled)
            finally:
                session.close()
    results = payload.get("results") if isinstance(payload, dict) else None
    if isinstance(results,list):
        for job,row in zip(jobs,results):
            if row.get('alignment_item') != job['alignment_item']:
                raise RuntimeError('对齐 worker 的 acoustic parent/原文/span/时间基准与请求不符')
    if not isinstance(results, list) or [str(row.get("id")) for row in results] != [job["id"] for job in jobs]:
        raise RuntimeError("对齐 worker 返回的任务缺失、重复或乱序")
    from .alignment_backend import receipt_matches
    if not receipt_matches(payload, identity):
        raise RuntimeError('对齐 worker 实际模型或推理身份不符，拒绝采用结果')
    if (payload.get("policy") != policy or payload.get("audio_sha256") != digest
            or payload.get("protocol") != ALIGNER_PROTOCOL):
        raise RuntimeError("对齐 worker 回执与输入不一致")
    if audio_spec.get('audio_clock_identity'):
        payload.update(audio_clock_identity=audio_spec['audio_clock_identity'],window_hashes=audio_spec['window_hashes'])
    for job, row in zip(jobs, results):
        expected_hash = audio_spec.get('window_hashes', {}).get(job['id'])
        if expected_hash and row.get('audio_window_sha256') != expected_hash:
            raise RuntimeError('对齐 worker 实际 PCM 窗口与请求不一致')
        if any(row.get(key) != job.get(key) for key in ('language','window_start_ms','window_end_ms')):
            raise RuntimeError('对齐 worker 时间基准或语言与请求不一致')
        if row.get("text") != job["text"]:
            raise RuntimeError("对齐 worker 改写了输入文字")
    return payload


def aligner_tokens(payload, *, source="qwen-forced-aligner"):
    """Reliable aligned pieces as timeline tokens (seconds); text is the original substring."""
    tokens = []
    for row in payload.get("results") or ():
        text = str(row.get("text") or "")
        if row.get('status') not in (None,'aligned'):
            continue
        text_revision = hashlib.sha256(text.encode("utf-8")).hexdigest()
        window_start = row.get("window_start_ms")
        window_end = row.get("window_end_ms")
        previous_char = previous_start = previous_end = -1
        candidates = (row.get('word_units') or []) + (row.get('char_units') or [])
        local_starts, local_ends = {}, {}
        for unit in candidates:
            if unit.get('start_local') is not None:
                local_starts.setdefault(unit.get('start_ms'), unit['start_local'])
            if unit.get('end_local') is not None:
                local_ends.setdefault(unit.get('end_ms'), unit['end_local'])
        for piece in row.get("segments") or ():
            try:
                start, end = int(piece["start_ms"]), int(piece["end_ms"])
                left, right = int(piece["char_start"]), int(piece["char_end"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if (not 0 <= left < right <= len(text) or left < previous_char
                    or not 0 <= start < end or start < previous_start or end < previous_end
                    or (isinstance(window_start, (int, float)) and start < window_start)
                    or (isinstance(window_end, (int, float)) and end > window_end)):
                continue
            fragment = text[left:right]
            if not fragment.strip():
                continue
            previous_char, previous_start, previous_end = right, start, end
            posterior = (min(local_starts[start], local_ends[end])
                         if start in local_starts and end in local_ends else None)
            score = {'confidence': posterior} if posterior is not None else {}
            tokens.append({"model":(row.get("effective_model_identity") or {}).get("model",payload.get("model")),
                           "alignment_origin":"official_compatibility" if row.get("compatibility_fallback") else "configured_model",
                           "text": fragment, "start": round(start / 1000.0, 3), "end": round(end / 1000.0, 3),
                           **score, "source": source, "confidence_available": posterior is not None,
                           "confidence_provenance": {"kind": "timestamp_slot_local_mass" if posterior is not None else "missing",
                                                     "is_transcript_correctness": False},
                           "granularity": piece.get("granularity"), "start_basis": piece.get("start_basis"),
                           "end_basis": piece.get("end_basis"), "alignment_job": str(row.get("id")),
                           "alignment_text_sha256": text_revision,
                           "alignment_key": re.sub(r"#\d+$", "", str(row.get("id")))})
    return sorted(tokens, key=lambda item: (item["start"], item["end"]))


def summarize_aligner_payload(payload):
    totals = {}
    statuses = {}
    for row in payload.get("results") or ():
        statuses[row.get("status")] = statuses.get(row.get("status"), 0) + 1
        for key, value in (row.get("stats") or {}).items():
            if isinstance(value, bool):
                totals[key] = totals.get(key, 0) + int(value)
            elif isinstance(value, (int, float)):
                totals[key] = totals.get(key, 0) + value
    return {"jobs": len(payload.get("results") or ()), "statuses": statuses, "stats": totals,
            "model": payload.get("model"), "model_revision": payload.get("model_revision"),
            "code": payload.get("code"), "unit_policy": payload.get("unit_policy"),
            "load_ms": payload.get("load_ms"), "inference_ms": payload.get("inference_ms")}


def _retry_japanese_alignment(audio, jobs, payload):
    """One tighter PCM pass for failed or collapsed Japanese source windows."""
    first = {row.get("id"): row for row in payload.get("results") or ()}
    if not first:
        return payload
    requested = []
    for job in jobs:
        row = first.get(job["id"], {})
        if row.get("status") == "aligned" and not (row.get("stats") or {}).get("compressed"):
            continue
        start, end = job["parent_pcm_range_ms"]
        if not 180 <= end - start <= 25000:
            continue
        left, right = max(0, start - 90), end + 90
        if (left, right) == (job["window_start_ms"], job["window_end_ms"]):
            continue
        requested.append(dict(job, window_start_ms=left, window_end_ms=right))
        if len(requested) == 48:
            break
    if not requested:
        return payload
    try:
        retry = run_qwen_aligner_worker(audio, requested)
    except CancelledError:
        raise
    except Exception as error:
        record_run_event("forced_alignment_range_retry", reason=type(error).__name__, attempted=len(requested), recovered=0)
        return payload
    targets = {job["id"]: job for job in requested}
    replacements = {}
    same_model = all(retry.get(key) == payload.get(key) for key in ("model", "model_revision", "code", "unit_policy"))
    if same_model:
        for row in retry.get("results") or ():
            target = targets.get(row.get("id"))
            if (target is None or row.get("text") != target["text"] or row.get("status") != "aligned"
                    or (row.get("stats") or {}).get("compressed") or not aligner_tokens({"results": [row]})):
                continue
            replacements[row["id"]] = row
    record_run_event("forced_alignment_range_retry", reason="tight_parent_pcm",
                     attempted=len(requested), recovered=len(replacements),
                     remaining_ids=[key for key in targets if key not in replacements])
    if not replacements:
        return payload
    return dict(payload, results=[replacements.get(job["id"], first.get(job["id"]))
                                  for job in jobs if job["id"] in replacements or job["id"] in first])


def transcribe_qwen_aligner_reference(audio_source, transcript_segments, *, language=None, raise_errors=False,
                                      evidence_dir=None):
    """Forced-align the primary transcript per segment with Qwen3-ForcedAligner.

    Runs in the main managed runtime (``qwen_aligner_worker.py``). Each segment
    is aligned inside its own padded window, so overlapping speakers are never
    forced into one monotonic sequence. Returns flat timeline tokens. A task
    keeps the primary model's coarse timeline when the aligner fails;
    ``raise_errors`` (the readiness check) raises the worker's own error instead.
    ``evidence_dir``: where the whole worker receipt is kept (``timing_evidence``).
    """
    from twobyteasr.subtitle_rules.language_rules import qwen_language_name, active_task_language
    language = language or qwen_language_name(active_task_language()) or "Chinese"
    # Since 2026-10-13 the worker runs on CPU (float32) when CUDA is absent;
    # same model and timestamp classes, slower. Its receipt names the device.
    owns_audio = isinstance(audio_source, (str, bytes, os.PathLike))
    audio = decode_audio_to_array(audio_source) if owns_audio else audio_source
    from twobyteasr.forced_alignment import segment_alignment_key
    from .source_duplicates import remove_exact_source_copies
    jobs = []
    seen = {}
    rows = remove_exact_source_copies(transcript_segments or (), record=record_run_event, stage="alignment_input")
    for row in rows:
        start_ms = int(round(float(row.get("start", 0.0)) * 1000))
        end_ms = int(round(float(row.get("end", 0.0)) * 1000))
        text = str(row.get("text") or "")
        if end_ms - start_ms < 180 or not content_only(text):
            continue
        key = segment_alignment_key(row.get("speaker"), row.get("start", 0.0), row.get("end", 0.0))
        seen[key] = seen.get(key, 0) + 1
        jobs.append({"id": key if seen[key] == 1 else f"{key}#{seen[key]}", "alignment_key": key,
                     "window_start_ms": max(0, start_ms - ALIGNER_WINDOW_PAD_MS),
                     "window_end_ms": end_ms + ALIGNER_WINDOW_PAD_MS, "text": text, "language": language,
                     "parent_ids":[str(row.get("segment_id") or key)],"parent_pcm_range_ms":[start_ms,end_ms],
                     "speaker":row.get("speaker"),"source_parts":[dict(source_id=row.get("segment_id") or key,char_start=0,char_end=len(text),raw_text=text,source_time=[start_ms/1000,end_ms/1000])],
                     "material_contiguous":True,"source_clock_verified":True})
    if not jobs:
        return []
    engine = "Qwen3 ForcedAligner"
    if str(((get_runtime_context().asr_settings_snapshot or {}).get("models") or {}).get("firered_asr_backend")) == "mfa_aligner":
        from . import mfa_aligner
        engine = "MFA（实验）" if mfa_aligner.handles(jobs) else engine
    if str(((get_runtime_context().asr_settings_snapshot or {}).get("models") or {}).get("firered_asr_backend")) in {"cohere_aligner", "cohere_aligner_nano"}:
        from . import cohere_backend
        engine = "Cohere Transcribe 2" if cohere_backend.handles(jobs) else engine
    print(f"   {engine}（{language}）：对齐 {len(jobs)} 段主力转写…")
    try:
        payload = run_qwen_aligner_worker(audio, jobs)
    except CancelledError:
        raise
    except AlignerUnavailableError as exc:
        if raise_errors:
            raise
        print(f"   [警告] {exc}")
        add_review_item(0.0, "缺少对齐模型", str(exc), priority=3, severity="warning")
        return []
    except Exception as exc:
        if raise_errors:
            raise
        print(f"   [警告] Qwen3 ForcedAligner 失败，保留主力模型粗时间轴：{exc}")
        if windows_commit_limit_error(exc):
            advice = ("电脑可用内存不足（Windows 虚拟内存/页面文件太小），Qwen3 对齐模型没有加载，本次保留主力模型粗时间轴。"
                      "关闭其他占内存的程序，或把页面文件设为“系统管理的大小”后重新识别。")
            print(f"   [提示] {advice}")
            add_review_item(0.0, "时间轴模型失败", advice, priority=2)
        else:
            add_review_item(0.0, "时间轴模型失败", str(exc)[:160], priority=2)
        return []
    if language == "Japanese":
        payload = _retry_japanese_alignment(audio, jobs, payload)
    if not owns_audio and str(language).casefold() in {'english', 'japanese'}:
        # Reuse is task-private and checked again against the exact PCM hash,
        # model receipt, source text and speaker before any cue is attached.
        context = get_runtime_context()
        context.segment_alignment_evidence = {'audio': audio, 'payload': payload,
                                              'language': language, 'job_id': context.job_id}
    tokens = aligner_tokens(payload)
    failed_rows = [row for row in payload.get('results') or () if row.get('status') != 'aligned']
    if failed_rows or not tokens:
        record_run_event('forced_alignment_degraded', stage='segments', model=payload.get('model'),
                         failed_windows=len(failed_rows), total_windows=len(jobs),
                         reason='no_usable_measured_span' if not tokens else 'partial_window_failure')
        for row in failed_rows or [{'window_start_ms':0,'id':'all'}]:
            add_review_item(float(row.get('window_start_ms',0))/1000, '时间轴对齐待检查',
                '该窗口没有新的可靠声学时间，保留主力转写或已有可靠时间；可检查原文、音频范围后局部重试。',
                priority=2,severity='warning')
    from .timing_evidence import save_aligner_payload
    saved = save_aligner_payload(evidence_dir, "segments", language, payload)
    record_run_event("forced_alignment", stage="segments", language=language, **summarize_aligner_payload(payload),
                     **({"evidence": saved} if saved else {}))
    print(f"   [{'降级' if failed_rows or not tokens else '完成'}] {engine}：{len(tokens)} 个可靠时间片。")
    return tokens


def resolve_whisper_local_source():
    """Return the pinned local Whisper large-v3-turbo directory."""
    env_dir = os.environ.get("2BYTEASR_WHISPER_DIR", "").strip()
    candidates = [os.path.expanduser(env_dir)] if env_dir else []
    from twobyteasr.runtime_paths import iter_model_dir_candidates

    candidates.extend(str(path) for path in iter_model_dir_candidates("Whisper-large-v3-turbo"))
    candidates.extend(
        [
            os.path.join(SCRIPT_DIR, "models", "Whisper-large-v3-turbo"),
            os.path.join(SCRIPT_DIR, "models", "whisper-large-v3-turbo"),
        ]
    )
    seen = set()
    for candidate in candidates:
        normalized = os.path.normcase(os.path.abspath(candidate))
        if normalized in seen:
            continue
        seen.add(normalized)
        if os.path.isfile(os.path.join(candidate, "config.json")):
            return candidate
    return ""


def transcribe_whisper_reference(audio_path, speech_regions, shared_audio=None, *, model_dir=None):
    """Produce review chunks with the pinned local Whisper large-v3-turbo model."""
    import gc
    from ..subtitle_rules.language_rules import active_task_language, normalize_language
    if getattr(sys, "frozen", False):
        source = resolve_whisper_local_source()
        if not source:
            raise RuntimeError("Whisper large-v3-turbo 未完整安装，请先在模型工坊下载。")
        with tempfile.TemporaryDirectory(prefix="whisper_worker_") as tmp:
            folder = Path(tmp)
            if shared_audio is not None:
                audio_path = folder / "audio.wav"
                write_pcm16_wav(str(audio_path), shared_audio)
            manifest, output = folder / "manifest.json", folder / "result.json"
            language = normalize_language(get_runtime_context().requested_language)
            if language == 'auto':
                language = normalize_language(active_task_language())
            manifest.write_text(json.dumps(dict(path=os.path.abspath(audio_path), regions=speech_regions,
                                               language=language)), encoding="utf-8")
            worker = os.path.join(os.path.abspath(SCRIPT_DIR), "sensevoice_worker.py")
            result = _run_isolated_asr_worker(
                [_main_worker_python(), "-I", "-X", "utf8", worker, "--model-key", "whisper_turbo",
                 "--model-dir", source, "--manifest", str(manifest), "--output", str(output)],
                str(output), model_id="WHISPER", audio_input="shared_audio", model_path=source, entrypoint="sensevoice_worker.py")
            if result.get("silent"):
                raise NoRecognizedTextError("Whisper 没有生成有效文字。")
            return result["results"]
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
    from twobyteasr.model_integrity import verify_model_files

    source = model_dir or resolve_whisper_local_source()
    if not source:
        raise RuntimeError("Whisper large-v3-turbo 未完整安装，请先在模型工坊下载。")
    verify_model_files("whisper_turbo", source)
    owns_audio = shared_audio is None
    audio = decode_audio_to_array(audio_path) if owns_audio else shared_audio
    chunks = build_qwen_asr_chunks(audio, speech_regions, AUDIO_SAMPLE_RATE,
                                   local_pause_split=True, focus_speech=True)
    if not chunks:
        return []
    device = torch.device("cuda:0" if _cuda_runtime_ready() else "cpu")
    dtype = torch.float16 if device.type == "cuda" else torch.float32
    model = None
    processor = None
    try:
        print(
            "   加载 Whisper large-v3-turbo，生成多语种文字复核证据"
            f"（{device.type.upper()}）..."
        )
        processor = AutoProcessor.from_pretrained(source, local_files_only=True)
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            source,
            local_files_only=True,
            torch_dtype=dtype,
            low_cpu_mem_usage=True,
        ).to(device)
        model.eval()
        requested_language = normalize_language(get_runtime_context().requested_language)
        if requested_language == 'auto':
            requested_language = normalize_language(active_task_language())
        supported = getattr(model.generation_config, "lang_to_id", {}) or {}
        if requested_language != 'auto' and supported and f'<|{requested_language}|>' not in supported:
            raise ValueError(f'本機 Whisper 不支援所選語言（{requested_language}）。')
        whisper_language = requested_language if requested_language != 'auto' else None
        record_run_event("whisper_reference_language", requested=requested_language or "auto",
                         generation_language=whisper_language or "auto")
        batch_size = 4 if device.type == "cuda" else 1
        references = []
        for offset in range(0, len(chunks), batch_size):
            _raise_if_queue_cancelled()
            batch = chunks[offset : offset + batch_size]
            inputs = processor(
                [item["audio"][0] for item in batch],
                sampling_rate=AUDIO_SAMPLE_RATE,
                return_tensors="pt",
                # Without a language Whisper first listens which one it is, and that
                # step only takes a full 30 s window: every shorter clip failed there.
                padding=True if whisper_language else "max_length",
                return_attention_mask=True,
            )
            generation_inputs = {
                "input_features": inputs.input_features.to(device=device, dtype=dtype),
                "task": "transcribe",
            }
            if whisper_language:
                generation_inputs["language"] = whisper_language
            attention_mask = getattr(inputs, "attention_mask", None)
            if attention_mask is not None:
                generation_inputs["attention_mask"] = attention_mask.to(device)
            with torch.inference_mode():
                generated_ids = model.generate(**generation_inputs)
            texts = processor.batch_decode(generated_ids, skip_special_tokens=True)
            if not isinstance(texts, (list, tuple)) or len(texts) != len(batch):
                raise RuntimeError("Whisper worker returned an incomplete batch of audio windows")
            for chunk, text in zip(batch, texts):
                cleaned = clean_subtitle_text(_worker_text(text, "whisper_turbo"))
                if content_only(cleaned):
                    references.append(
                        {
                            "start": chunk.get("speech_start", chunk["start"]),
                            "end": chunk.get("speech_end", chunk["end"]),
                            "text": cleaned,
                            "source": "whisper-large-v3-turbo",
                            "timestamp_source": "vad_window",
                            "decoder_window": [chunk["start"], chunk["end"]],
                        }
                    )
            completed = min(offset + len(batch), len(chunks))
            print(
                f"      [Whisper 进度] {completed}/{len(chunks)} 个短块已处理"
                f"（{device.type.upper()}）",
                flush=True,
            )
        if not references:
            raise NoRecognizedTextError("Whisper 没有生成有效文字。")
        print(f"   [完成] Whisper：{len(references)}/{len(chunks)} 个复核短块。")
        return references
    finally:
        if model is not None:
            del model
        if processor is not None:
            del processor
        if owns_audio and audio is not None:
            del audio
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def reference_chunks_to_timeline_tokens(chunks, *, source="reference-timeline"):
    """Turn timestamped ASR chunks into conservative subtitle-timeline tokens.

    Whisper exposes reliable chunk boundaries in this integration, not true
    forced-alignment word boundaries.  We therefore distribute visible text
    inside each chunk and label the source explicitly instead of pretending it
    is word-level alignment.
    """
    tokens = []
    for chunk in chunks or ():
        text = clean_subtitle_text(chunk.get("text", ""))
        pieces = re.findall(r"[\u3400-\u9fff]|[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*|[^\s]", text)
        if not pieces:
            continue
        start, end = _transcript_interval(chunk, source)
        step = (end - start) / len(pieces)
        for index, piece in enumerate(pieces):
            token_start = start + index * step
            token_end = end if index == len(pieces) - 1 else start + (index + 1) * step
            tokens.append(
                {
                    "text": piece,
                    "start": token_start,
                    "end": token_end,
                    "confidence": 0.70,
                    "source": source,
                }
            )
    return tokens


_FUNASR_MODEL_DIRS = {
    "sensevoice": "SenseVoiceSmall",
    "paraformer": "Paraformer-zh",
    "funasr_nano": "Fun-ASR-Nano-2512",
}


def resolve_funasr_local_source(model_key):
    directory = _FUNASR_MODEL_DIRS.get(str(model_key), "")
    if not directory:
        return ""
    env_name = f"2BYTEASR_{str(model_key).upper()}_DIR"
    env_dir = os.environ.get(env_name, "").strip()
    from twobyteasr.runtime_paths import iter_model_dir_candidates

    candidates = [os.path.expanduser(env_dir)] if env_dir else []
    candidates.extend(str(path) for path in iter_model_dir_candidates(directory))
    candidates.append(os.path.join(SCRIPT_DIR, "models", directory))
    for candidate in candidates:
        if os.path.isfile(os.path.join(candidate, "configuration.json")):
            return candidate
    return ""


class NoRecognizedTextError(RuntimeError):
    """The model answered every chunk and none held any text.

    FireRed raises it too since 2026-12-11. SenseVoice / Fun-ASR Nano:
    incremental recognition skips such a chunk as silence. 2026-10-23 (user
    log): it matched only the in-process wording, so the packaged app's worker
    (tags such as <|BGM|> and nothing else) discarded the whole incremental run.
    """


def _clean_funasr_text(value):
    text = re.sub(r"<\|[^|>]+\|>", "", str(value or ""))
    return clean_subtitle_text(text)


def _funasr_display_units(text):
    return [s for s in re.findall(r"[\u3400-\u9fff]|[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*|[^\s]", text)
            if content_only(s)]


def _cif_slot(pair):
    """Preserve local ms edges (including negatives) in JSON-safe evidence."""
    import math

    if not isinstance(pair, (tuple, list)):
        return None if pair is None else repr(pair)
    return [v if isinstance(v, (str, int)) or v is None or
            (isinstance(v, float) and math.isfinite(v)) else repr(v) for v in pair[:2]]


def _project_cif_grid(units, timestamps, stamps, base_start):
    """Keep each original slot once. A guessed text/slot association is not CIF."""
    n, m = len(units), len(stamps)
    groups = min(n, m)
    tokens = []
    for i in range(groups):
        left, right = i*n//groups, (i+1)*n//groups
        a, b = i*m//groups, (i+1)*m//groups
        start, end = stamps[a][0], stamps[b-1][1]
        pieces = units[left:right]
        # A tiny slot cannot carry multiple millisecond-resolution units.
        if end - start < len(pieces):
            pieces = [_join_word_texts(pieces)]
        for j, text in enumerate(pieces):
            lo = round(base_start + (start + (end-start)*j/len(pieces))/1000, 3)
            hi = round(base_start + (start + (end-start)*(j+1)/len(pieces))/1000, 3)
            if hi <= lo:
                return []
            projection = dict(reason='unit_slot_mismatch', base_start_s=base_start,
                              slot_count=m, unit_count=n, first_slot=a,
                              slots_ms=[_cif_slot(t) for t in timestamps[a:b]] if j == 0 else [])
            tokens.append(dict(text=text, start=lo, end=hi, confidence=.66,
                               source='paraformer-distributed', cif_projection=projection))
    return tokens


def _cif_intervals(timestamps, duration):
    """Return ms edges and an estimate flag for each observation, without dropping a slot."""
    import math
    if not isinstance(timestamps, (list, tuple)) or not timestamps:
        return []
    limit = duration * 1000. if duration is not None else None

    def clock(pair):
        if not isinstance(pair, (list, tuple)) or len(pair) < 2 or any(isinstance(v, bool) for v in pair[:2]):
            return None
        try:
            start, end = float(pair[0]), float(pair[1])
        except (TypeError, ValueError, OverflowError):
            return None
        if not (math.isfinite(start) and math.isfinite(end)):
            return None
        # A small negative leading edge is normal for Paraformer.
        start = max(0., start)
        if limit is not None:
            if end > limit + 1.:
                return None
            end = min(end, limit)
        return (start, end, False) if end > start else None

    stamps = [clock(pair) for pair in timestamps]
    # A collision alone cannot tell which of two neighbours is wrong.
    damaged = set()
    previous = None
    for index, stamp in enumerate(stamps):
        if stamp is None:
            continue
        if previous is not None and stamp[0] < stamps[previous][1]:
            damaged.update((previous, index))
        previous = index
    for index in damaged:
        stamps[index] = None
    if not any(stamps):
        return []
    i = 0
    while i < len(stamps):
        if stamps[i] is not None:
            i += 1
            continue
        first = i
        while i < len(stamps) and stamps[i] is None:
            i += 1
        left = stamps[first - 1][1] if first else 0.
        right = stamps[i][0] if i < len(stamps) else limit
        if right is None or right - left < i - first:
            return []
        step = (right - left) / (i - first)
        for at in range(first, i):
            stamps[at] = (left + step * (at - first), left + step * (at - first + 1), True)
    return stamps


def funasr_timestamp_tokens(result, *, base_start=0.0, source="paraformer", duration=None):
    """Normalize FunASR millisecond timestamps to the pipeline token contract."""
    if not isinstance(result, dict):
        return []
    timestamps = result.get("timestamp") or result.get("timestamps") or []
    # Some FunASR/ModelScope combinations serialize timestamps before returning
    # them.  Treat that as the same public result shape instead of silently
    # turning a successful transcription into zero timeline units.
    if isinstance(timestamps, str):
        try:
            timestamps = ast.literal_eval(timestamps)
        except (SyntaxError, ValueError):
            timestamps = []
    valid = _cif_intervals(timestamps, duration)
    if not valid:
        return []
    from ..subtitle_rules.text_rules import content_exact
    supplied = result.get("tokens") or result.get("token")
    if isinstance(supplied, str):
        units = supplied.split()
    elif isinstance(supplied, (list, tuple)):
        units = [str(item) for item in supplied]
    else:
        units = []
    original = _clean_funasr_text(result.get("text", ""))
    if len(units) != len(valid) or (original and content_exact("".join(units)) != content_exact(original)):
        # Exact provider labels can cover whole words. Without them there must
        # be one clock per lexical unit; never discard surplus slots by zip.
        lexical = _funasr_display_units(original)
        if supplied or len(lexical) != len(valid):
            return _project_cif_grid(lexical, timestamps, valid, base_start)
        units = lexical
    tokens = []
    repaired = any(stamp[2] for stamp in valid)
    for index, (unit, stamp) in enumerate(zip(units, valid)):
        text = _clean_funasr_text(unit)
        start = round(base_start + stamp[0] / 1000., 3)
        end = round(base_start + stamp[1] / 1000., 3)
        if end <= start:
            return []
        if content_only(text):
            tokens.append(
                {
                    "text": text,
                    "start": start,
                    "end": end,
                    "confidence": 0.66 if stamp[2] else 0.82,
                    "source": "paraformer-distributed" if stamp[2] else source,
                }
            )
            if repaired:
                tokens[-1]["cif_projection"] = dict(
                    reason="repaired_grid", base_start_s=base_start, first_slot=index,
                    slot_count=len(valid), unit_count=len(units), slots_ms=[_cif_slot(timestamps[index])])
    if original and content_exact("".join(t["text"] for t in tokens)) != content_exact(original):
        return []
    if original and re.search("[A-Za-z]", original) and not repaired:
        from .transcript_fidelity import word_tokens
        return word_tokens(original, tokens) or tokens
    return tokens


def _funasr_generate(model, wav_path, model_key):
    options = {"input": wav_path, "cache": {}, "batch_size_s": 60}
    from .language_guard import funasr_language_options
    options.update(funasr_language_options(model_key, get_runtime_context().requested_language))
    if model_key == "paraformer":
        # FunASR defaults pred_timestamp to False.  Without this flag inference
        # still succeeds and returns text, but no character timeline, which used
        # to be misreported as "主力转写没有生成可用片段".
        options.update(pred_timestamp=True)
    try:
        return model.generate(**options)
    except TypeError:
        if options.get('language') not in {None, 'auto'}:
            raise
        return model.generate(input=wav_path)


def _load_funasr_model(model_key):
    cached = _session_funasr_model(model_key)
    if cached is not None:
        return cached
    import torch
    from funasr import AutoModel
    from twobyteasr.model_integrity import verify_model_files

    source = resolve_funasr_local_source(model_key)
    if not source:
        raise RuntimeError(f"{model_key} 未完整安装，请先在模型工坊下载。")
    verify_model_files(model_key, source)
    device = "cuda:0" if _cuda_runtime_ready() else "cpu"
    load_started = time.perf_counter()
    model_and_device = (
        AutoModel(model=source, device=device, disable_update=True),
        device,
    )
    _record_session_model_load(model_key, time.perf_counter() - load_started)
    return _reuse_or_remember_funasr_model(model_key, model_and_device)


def transcribe_funasr_reference(model_key, audio_path, speech_regions, shared_audio=None):
    """Run SenseVoice or Fun-ASR Nano over the same review chunks as Qwen."""
    import gc

    if model_key not in {"sensevoice", "funasr_nano"}:
        raise ValueError(f"Unsupported FunASR review model: {model_key}")
    owns_audio = shared_audio is None
    audio = decode_audio_to_array(audio_path) if owns_audio else shared_audio
    chunks = build_qwen_asr_chunks(audio, speech_regions, AUDIO_SAMPLE_RATE, local_pause_split=True)
    if not chunks:
        return []
    if getattr(sys, "frozen", False):
        # 三十一轮：frozen 宿主不带 torch/funasr，进程内加载必炸且异常
        # 曾被上游吞成空结果（"识别失败，请检查模型与运行日志"）。走
        # main venv 子进程（与 Qwen3-ASR 同构），一次进程跑完所有块。
        return _transcribe_funasr_worker(model_key, chunks)
    model = None
    temporary_paths = []
    try:
        model, device = _load_funasr_model(model_key)
        print(f"   加载 {model_key}，生成本地文字复核证据（{device}）...")
        references = []
        for index, chunk in enumerate(chunks, 1):
            _raise_if_queue_cancelled()
            handle = tempfile.NamedTemporaryFile(prefix="2byteasr_funasr_", suffix=".wav", delete=False)
            wav_path = handle.name
            handle.close()
            temporary_paths.append(wav_path)
            write_pcm16_wav(wav_path, chunk["audio"][0])
            row = funasr_single_row(_funasr_generate(model, wav_path, model_key))
            text = _clean_funasr_text(row["text"])
            if content_only(text):
                references.append(
                    {
                        "start": chunk.get("speech_start", chunk["start"]),
                        "end": chunk.get("speech_end", chunk["end"]),
                        "text": text,
                        "source": model_key,
                    }
                )
            print(f"      {model_key} 短块 {index}/{len(chunks)}", flush=True)
        if not references:
            raise NoRecognizedTextError(f"{model_key} 没有生成有效文字。")
        return references
    finally:
        if model is not None and not _funasr_model_is_session_owned(model_key, model):
            del model
        for path in temporary_paths:
            try:
                os.unlink(path)
            except OSError:
                pass
        if owns_audio and audio is not None:
            del audio
        gc.collect()


def transcribe_paraformer_timeline(audio_source, *, force=False):
    """Generate Chinese token timestamps with the pinned local Paraformer model."""
    import gc

    backend = str(_legacy_runtime_value("FIRERED_ASR_BACKEND", FIRERED_ASR_BACKEND))
    if backend != "paraformer" and not force:
        return []
    owns_audio = isinstance(audio_source, (str, bytes, os.PathLike))
    audio = decode_audio_to_array(audio_source) if owns_audio else audio_source
    model = None
    wav_path = ""
    try:
        if getattr(sys, "frozen", False):
            chunk = dict(start=0., end=len(audio) / AUDIO_SAMPLE_RATE, audio=(audio, AUDIO_SAMPLE_RATE))
            row, = _transcribe_funasr_worker("paraformer", [chunk], native=True)
        else:
            model, device = _load_funasr_model("paraformer")
            handle = tempfile.NamedTemporaryFile(prefix="2byteasr_paraformer_", suffix=".wav", delete=False)
            wav_path = handle.name
            handle.close()
            write_pcm16_wav(wav_path, audio)
            print(f"   加载 Paraformer，生成中文时间戳（{device}）...")
            row = funasr_single_row(_funasr_generate(model, wav_path, "paraformer"))
        tokens = funasr_timestamp_tokens(row, source="paraformer", duration=len(audio) / AUDIO_SAMPLE_RATE)
        if not tokens and isinstance(row, dict):
            # Keep Paraformer usable across hub/model revisions which omit CIF
            # timestamps despite the request.  This is explicitly a conservative
            # whole-audio distribution, not claimed as word-level alignment.
            text = _clean_funasr_text(row.get("text", ""))
            pieces = _funasr_display_units(text)
            duration = max(0.02, len(audio) / float(AUDIO_SAMPLE_RATE))
            if pieces:
                step = duration / len(pieces)
                tokens = [
                    {
                        "text": piece,
                        "start": round(index * step, 3),
                        "end": round((index + 1) * step, 3),
                        "confidence": 0.66,
                        "source": "paraformer-distributed",
                    }
                    for index, piece in enumerate(pieces)
                ]
                print(
                    "   [提示] Paraformer 未返回 CIF 时间戳，已按完整音频时长保守分配文字时间。"
                )
        print(f"   [完成] Paraformer：生成 {len(tokens)} 个时间单元。")
        return tokens
    except CancelledError:
        raise
    except Exception as exc:
        if force:
            raise
        print(f"   [警告] Paraformer 时间轴失败，保留 MOSS 粗时间轴：{exc}")
        add_review_item(0.0, "时间轴模型失败", str(exc)[:160], priority=2)
        return []
    finally:
        if model is not None and not _funasr_model_is_session_owned("paraformer", model):
            del model
        if wav_path:
            try:
                os.unlink(wav_path)
            except OSError:
                pass
        if owns_audio and audio is not None:
            del audio
        gc.collect()


atexit.register(end_local_asr_session, force=True)


def build_qwen_asr_context(media_path):
    """Use Qwen's existing context input for pinned canonical spelling hints."""
    if get_runtime_context().language_guard_repair:
        return ''
    from .content_scene import runtime_content_scene
    scene = runtime_content_scene()
    context = _qwen_context_prefix(scene, media_path)
    record_run_event("asr_content_context_prepared", model="Qwen3-ASR",
        prompt_version="qwen-context-v2-shared-scene", content_scene=scene.to_dict(),
        context_characters=len(context))
    return context + _qwen_hotword_context()


def _qwen_context_prefix(scene, media_path):
    media_title = os.path.splitext(os.path.basename(media_path))[0]
    return (
        f"当前字幕场景：{scene.summary()}。素材名称《{media_title}》。"
        "请忠实转写实际语音，场景和词库只用于理解专名，"
        "不要凭文件名或比赛知识补写未说内容。"
    )


def _qwen_hotword_context():
    context = ""
    from ..glossary.terminology import recognition_hotword_readings, recognition_hotwords, runtime_snapshot
    snapshot = runtime_snapshot()
    terms = []
    cost = 0
    for term in recognition_hotwords(snapshot):
        if len(terms) >= QWEN_CONTEXT_MAX_TERMS or cost + len(term) > QWEN_CONTEXT_MAX_CHARS:
            break
        terms.append(term)
        cost += len(term) + 1
    if terms:
        context += "用户已确认的专名写法：" + "、".join(terms) + "。仅在实际语音提到时采用，保持大小写和数字，不得补写未说内容。"
    # 2026-11-18 (鳴潮 special): a written form alone (鎖暝) does not tell the model how the
    # name sounds; the user's kana aliases (サメイ) do. Only names already listed above.
    readings, spent = [], 0
    for canonical, kana in recognition_hotword_readings(snapshot, terms).items():
        item = canonical + "＝" + "／".join(kana)
        if spent + len(item) > QWEN_CONTEXT_READING_CHARS:
            break
        readings.append(item)
        spent += len(item) + 1
    if readings:
        context += "这些专名的读音：" + "、".join(readings) + "。听到这些读音时写成等号左边的写法。"
    return context


MULTIPART_PROMPT_CHARS = 900


def effective_qwen_hotwords(protocol):
    """The part of the prompt occupied by spelling and reading hints only."""
    owner = get_runtime_context()
    if owner.language_guard_repair:
        return ''
    text = _qwen_hotword_context()
    if text and protocol in {'openai_transcription', 'azure_transcription'}:
        from .content_scene import runtime_content_scene
        prefix = _qwen_context_prefix(runtime_content_scene(), owner.media_path)
        text = text[:max(0, MULTIPART_PROMPT_CHARS - len(prefix))]
    return text


# Qwen3-ASR reads this context in every window: keep it a bounded hint, not a dictionary.
QWEN_CONTEXT_MAX_TERMS = 96
QWEN_CONTEXT_MAX_CHARS = 900
QWEN_CONTEXT_READING_CHARS = 600


def _qwen_context_receipt(context):
    """Describe the text actually handed to the adapter, including overrides."""
    from .content_scene import runtime_content_scene
    scene = runtime_content_scene()
    text = str(context or "")
    shared = text.startswith(f"当前字幕场景：{scene.summary()}。")
    return {
        "prompt_version": "qwen-context-v2-shared-scene" if shared else "custom-context",
        "context_sha256": hashlib.sha256(text.encode("utf8")).hexdigest(),
        "context_characters": len(text),
        "content_scene": scene.to_dict() if shared else {},
    }


def build_qwen_asr_chunks(
    audio,
    speech_regions,
    sampling_rate=16000,
    *,
    chunk_seconds=None,
    max_merge_gap_seconds=None,
    local_pause_split=False,
    focus_speech=False,
):
    """把 VAD 人声区间合并成短块，避免 Qwen 自回归解码整段长音频。

    三十六轮：块长可参（API 主力传 10s——MAI 等 API 的 segment 粒度是
    "大停顿"级，连续语流会整段共享一个时间戳，块越短匀速兜底的误差上界
    越小，且短上下文明显改善数字串烧等文本质量）。同一区间的切分缝
    不互相 pad：0.4s 双侧 pad 重叠曾让边界词被两块各识别一遍（"150"
    实录重复），pad 只留在区间外侧。max_merge_gap_seconds（API 主力
    传 1.0）：间隔超过该值的相邻区间不得合并——合并会把中间静音一起
    发给 API 并摊进字幕时间（0.2-1.6 与 5.0-6.4 合成 0-6.6 一行的实录）。
    """
    limit_seconds = float(
        chunk_seconds if chunk_seconds is not None else QWEN_ASR_CHUNK_SECONDS
    )
    audio_seconds = len(audio) / sampling_rate
    regions = [
        {
            "start": max(0.0, float(item["start"])),
            "end": min(audio_seconds, float(item["end"])),
        }
        for item in speech_regions
        if float(item["end"]) > float(item["start"])
    ]
    if local_pause_split:
        # The incremental route can supply a single 45 s range before VAD
        # completes. Consolidate overlaps first, including both outer pads.
        from .vad import merge_regions
        from .quiet_cut import internal_pause_cuts
        _raise_if_queue_cancelled()
        regions = merge_regions([r for r in regions if r["end"] > r["start"]],
                                tolerance=2 * QWEN_ASR_AUDIO_PAD_SECONDS)
        if not regions and audio_seconds:
            regions = [{"start": 0., "end": audio_seconds}]
    if not regions:
        regions = []
        offset = 0.0
        while offset < audio_seconds:
            regions.append(
                {
                    "start": offset,
                    "end": min(audio_seconds, offset + limit_seconds),
                }
            )
            offset += limit_seconds

    def _merge_exceeded(start, end, current_start, current_end):
        if end - current_start > limit_seconds:
            return True
        if max_merge_gap_seconds is None:
            return False
        return start - current_end > float(max_merge_gap_seconds)

    merged_ranges = []
    current_start = None
    current_end = None
    for region in regions:
        start = region["start"]
        end = region["end"]
        if current_start is None:
            current_start, current_end = start, end
            continue
        if _merge_exceeded(start, end, current_start, current_end):
            merged_ranges.append((current_start, current_end))
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    if current_start is not None:
        merged_ranges.append((current_start, current_end))

    # 三十一轮：单条超过上限的区间（增量层给 45s 合成区间）也要切开——
    # 原判断只在合并下一段时生效，超长单区间会整体透传成一条巨型 cue
    # （用户实录：一条 40s/48 字大段，chunk 内没有任何时间戳）。
    # 三十六轮：同一区间的切分缝不互相 pad（否则缝两侧各带 0.2s pad，
    # 边界词会被两块各识别一遍，"150" 用户实录重复），pad 只留区间外侧。
    pieces = []  # (start, end, pad_left, pad_right)
    quiet_edges = {}
    for start, end in merged_ranges:
        piece_start = start
        pauses = (internal_pause_cuts(audio, sampling_rate, start, end, check=_raise_if_queue_cancelled,
                                      edge_seconds=.65)
                  if local_pause_split else [])
        for seam, before, after in pauses:
            quiet_edges[seam] = (before, after)
        for seam in [mid for mid, _, _ in pauses if start < mid < end] + [end]:
            stop = seam
            # A 25 s decoder ceiling must not split a short utterance just
            # because long silent padding precedes it. Retain context on both
            # sides and keep all coordinates relative to the full recording.
            if local_pause_split and (focus_speech or stop - piece_start > limit_seconds):
                if piece_start in quiet_edges:
                    before, after = quiet_edges[piece_start]
                    piece_start = max(piece_start, after - .4)
                    quiet_edges[piece_start] = (before, after)
                if stop in quiet_edges:
                    before, after = quiet_edges[stop]
                    stop = min(stop, before + .4)
                    quiet_edges[stop] = (before, after)
            while stop - piece_start > limit_seconds:
                cut = piece_start + limit_seconds
                if chunk_seconds is None and limit_seconds >= 2:
                    from .quiet_cut import quiet_offset
                    right = round(cut * sampling_rate)
                    left = max(round(piece_start * sampling_rate), right - sampling_rate)
                    cut = (left + quiet_offset(audio[left:right], sampling_rate)) / sampling_rate
                pieces.append((piece_start, cut, piece_start == start, False))
                piece_start = cut
            if stop > piece_start:
                pieces.append((piece_start, stop, piece_start == start, stop == end))
            piece_start = seam

    chunks = []
    for start, end, pad_left, pad_right in pieces:
        padded_start = max(0.0, start - QWEN_ASR_AUDIO_PAD_SECONDS) if pad_left else start
        padded_end = (
            min(audio_seconds, end + QWEN_ASR_AUDIO_PAD_SECONDS)
            if pad_right
            else end
        )
        left = int(round(padded_start * sampling_rate))
        right = int(round(padded_end * sampling_rate))
        if right <= left:
            continue
        if focus_speech and local_pause_split:
            import numpy as np
            if not np.any(audio[left:right]):
                continue  # digital silence can elicit a stock transcript
        chunks.append(
            {
                "start": padded_start,
                "end": padded_end,
                "audio": (audio[left:right], sampling_rate),
            }
        )
        if start in quiet_edges or end in quiet_edges:
            # Keep at least 80 ms of context at each quiet edge, retaining
            # the complete sample range and worker timestamp contract above.
            lo = quiet_edges[start][1] - .08 if start in quiet_edges else padded_start
            hi = quiet_edges[end][0] + .08 if end in quiet_edges else padded_end
            if padded_start <= lo < hi <= padded_end:
                chunks[-1].update(speech_start=lo, speech_end=hi)
    return chunks


def _pcm16_wav_bytes(audio, sampling_rate=AUDIO_SAMPLE_RATE):
    import numpy as np

    pcm = np.clip(np.asarray(audio), -1.0, 1.0)
    pcm = np.rint(pcm * 32767.0).astype("<i2", copy=False)
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(int(sampling_rate))
        wav_file.writeframes(pcm.tobytes())
    return stream.getvalue()


def _qwen_api_text(payload):
    choices = payload.get("output", {}).get("choices", [])
    if not choices:
        return ""
    from ..providers.response_json import final_content, reasoning_markup
    content = choices[0].get("message", {}).get("content", [])
    if isinstance(content, list):
        from ..providers.reasoning_adapter import has_reasoning
        blocks = [item for item in content if not has_reasoning({"content": [item]})]
        if any(not isinstance(item, dict) or not isinstance(item.get("text"), str) for item in blocks):
            raise ValueError("ASR content: invalid text block")
        content = "".join(item["text"] for item in blocks)
    if not isinstance(content, str):
        raise ValueError("ASR content: expected text or text blocks")
    # A wrapper can span multiple blocks. Verify only after reassembly.
    if reasoning_markup(content):
        content = final_content(content)
        if reasoning_markup(content):
            raise ValueError("ASR content: ambiguous reasoning in transcript")
    return content.strip()


def _logprob_confidence(value, default=0.78):
    """Map whisper-style avg_logprob (<=0) into a 0..1 confidence; absent→default."""
    try:
        logprob = float(value)
    except (TypeError, ValueError):
        return float(default)
    if logprob > 0.0:
        return float(default)
    return max(0.0, min(1.0, 1.0 + logprob))


def _normalize_speaker_id(value):
    """把 diarization 返回的 speaker（int/str）归一成 S 命名（S00/S01…）。

    与 MOSS 说话人命名一致，便于复用下游说话人机制；注意是 file-local ID，
    不承诺跨文件身份稳定（三十八轮 SpeakerIdentityResolver 预留映射层）。
    """
    if value is None:
        return None
    if type(value) not in (str, int):
        raise ValueError("ASR speaker: invalid identifier")
    text = str(value).strip()
    if not text:
        return None
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        return text
    try:
        return f"S{int(digits):02d}"
    except (TypeError, ValueError):
        return text


def _worker_text(value, backend):
    # An explicit empty transcript can mean silence. A missing field cannot.
    if not isinstance(value, str):
        raise ValueError(f"ASR {backend}: missing or invalid text")
    return value.strip()


def _transcript_interval(item, field, start_key="start", end_key="end"):
    """Reject a broken timed row before any partial result leaves the adapter."""
    import math
    try:
        if not isinstance(item, dict) or any(isinstance(item.get(k), bool) for k in (start_key, end_key)):
            raise ValueError
        start, end = float(item.get(start_key)), float(item.get(end_key))
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"ASR {field}: invalid or missing {start_key}/{end_key}") from None
    return start, end


def _point_mark(item, *keys):
    """Where a zero-length punctuation mark stands, or None. Numbers only: a clock given as text or
    a flag is a broken row, not a mark."""
    from ..providers.mai_transcribe import is_point_mark
    if not isinstance(item, dict):
        return None
    start, end = item.get("start"), item.get("end")
    if (type(start) not in (int, float) or type(end) not in (int, float) or start != end
            or not 0 <= start < float("inf")
            or not is_point_mark(next((item[key] for key in keys if item.get(key)), None))):
        return None
    return float(start)


def _extract_transcription_segments(payload):
    """Normalize verbose_json segments to {start, end, text, confidence} rows.

    MAI can return a punctuation mark as a sentence of its own with no length (2026-12-31: one "？"
    refused a whole paid answer). It has no sound, so it never becomes a row: the sentence it closes
    takes it. Anything else without a length is still refused."""
    from ..providers.mai_transcribe import is_point_mark
    rows = []
    segments = payload.get("segments", [])
    if not isinstance(segments, list):
        raise ValueError("ASR segments: expected an array")
    for index, item in enumerate(segments):
        at = _point_mark(item, "text")
        if at is not None:
            speaker, before = _normalize_speaker_id(item.get("speaker")), rows[-1] if rows else None
            # Far from it or by someone else, the mark stays in payload["text"] only.
            if (before is not None and abs(at - before["end"]) <= .5 and speaker in (None, before["speaker"])
                    and not is_point_mark(before["transcript_text"].rstrip()[-1:])):
                before["transcript_text"] = before["transcript_text"].rstrip() + item["text"].strip()
                before["text"] = clean_subtitle_text(before["transcript_text"])
            continue
        start, end = _transcript_interval(item, f"segments[{index}]")
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"ASR segments[{index}]: invalid or missing text")
        rows.append(
            {
                "start": start,
                "end": end,
                "text": clean_subtitle_text(text),
                "transcript_text": text,
                "confidence": _logprob_confidence(item.get("avg_logprob")),
                "speaker": _normalize_speaker_id(item.get("speaker")),
            }
        )
    return rows


def _extract_transcription_words(payload):
    """Normalize verbose_json word timestamps (top-level or per-segment)."""
    raw = payload.get("words")
    if raw is not None and not isinstance(raw, list):
        raise ValueError("ASR words: expected an array")
    segments = [row for row in payload.get("segments") or [] if isinstance(row, dict)]
    if raw:
        transcript = payload.get("text") or "".join(
            row["text"] for row in segments if isinstance(row.get("text"), str))
        records = ((item, transcript) for item in raw)
    else:
        records = ((item, row.get("text")) for row in segments
                   if isinstance(row.get("words"), list) for item in row["words"])
    words = []
    for index, (item, owner_text) in enumerate(records):
        # MAI verbose_json can include zero-duration punctuation. Keep it
        # in the owning transcript, never as acoustic word evidence. A
        # matching character in a different turn cannot validate a marker.
        if _point_mark(item, "word", "text") is not None:
            value = item.get("word") or item.get("text")
            if (all(item.get(key) in (None, "", value) for key in ("word", "text"))
                    and isinstance(owner_text, str) and value.strip() in owner_text):
                continue
        start, end = _transcript_interval(item, f"words[{index}]")
        text = item.get("word") or item.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"ASR words[{index}]: invalid or missing text")
        words.append(
            {
                "start": start,
                "end": end,
                "text": text,
                "confidence": _logprob_confidence(item.get("avg_logprob")),
                "speaker": _normalize_speaker_id(item.get("speaker")),
            }
        )
    return words


def _inherit_word_speakers_from_segments(words, segments):
    """words[].speaker 缺失时按时间所处 segment/phrase 继承 diarization。

    官方口径：Azure 只给 phrase 级 speaker，OpenRouter 把它贴到 segment 与
    word——但 word 级可能缺失。缺失不得等于丢弃 diarization（三十八轮用户
    指令），按 word 时间中点落入的 segment 继承。
    """
    for word in words:
        if word.get("speaker") is not None:
            continue
        midpoint = (float(word["start"]) + float(word["end"])) / 2.0
        candidates = {segment.get("speaker") for segment in segments
                      if float(segment["start"]) <= midpoint <= float(segment["end"])
                      and segment.get("channel_id", 0) == word.get("channel_id", 0)
                      and (word.get("sentence_id") is None or segment.get("sentence_id") == word["sentence_id"])
                      and segment.get("speaker") is not None}
        if len(candidates) == 1:
            word["speaker"] = next(iter(candidates))
    return words


_UNSPACED_SCRIPT = re.compile(r"[぀-ヿ㐀-鿿豈-﫿ｦ-ﾟ]")


def _join_word_texts(texts) -> str:
    """Word texts as one line: Chinese and Japanese characters touch, words of
    space-separated scripts get one space (2026-10-25: MAI-Transcribe 2
    returns bare English words, and "".join made "Helloeveryone")."""
    def spaced(char):
        return char.isalnum() and not _UNSPACED_SCRIPT.match(char)

    line = ""
    for piece in texts:
        piece = str(piece or "")
        if (line and piece and not line[-1].isspace() and not piece[0].isspace() and spaced(piece[0])
                and (spaced(line[-1]) or line[-1] in ",.!?;:")):
            line += " "
        line += piece
    return line


def _sentences_at(segments):
    """The sentences around a moment, in their own order, without walking the whole recording for every word."""
    from bisect import bisect_right
    order = sorted(range(len(segments)), key=lambda i: float(segments[i]["start"]))
    opens = [float(segments[i]["start"]) - .05 for i in order]
    closes = [float(segments[i]["end"]) + .05 for i in order]
    latest, reach = float("-inf"), []
    for close in closes:
        latest = max(latest, close)
        reach.append(latest)

    def at(moment):
        found, place = [], bisect_right(opens, moment) - 1
        while place >= 0 and moment < reach[place]:
            if moment < closes[place]:
                found.append(order[place])
            place -= 1
        return [segments[i] for i in sorted(found)]
    return at


def _api_transcription_rows(result, chunk):
    """Expand one verbose_json chunk result into reference rows with real timing.

    相对时间戳以 chunk 音频切片起点（含 pad）为绝对偏移。三十八轮起
    **speaker change 是最高优先级的强制行边界**：一行绝不混合不同说话人的
    字，每行携带自己的 speaker（S 命名，file-local）；words 缺 speaker 时
    按时间所处 segment 继承 diarization。无 segments 时回退整块单行。
    """
    base = max(0.0, float(chunk["start"]))
    limit = max(base, float(chunk["end"]))
    if limit <= base:
        return []
    # Display cleanup must not become the authoritative transcript.
    segments = [dict(s, text=s["transcript_text"]) if isinstance(s, dict) and "transcript_text" in s else s
                for s in result.get("segments") or []]
    for index, segment in enumerate(segments):
        _transcript_interval(segment, f"segments[{index}]")
        if not isinstance(segment.get("text"), str) or not segment["text"].strip():
            raise ValueError(f"ASR segments[{index}]: invalid or missing text")
    for index, word in enumerate(result.get("words") or []):
        _transcript_interval(word, f"words[{index}]")
        value = word.get("text") or word.get("word")
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"ASR words[{index}]: invalid or missing text")
    words = _inherit_word_speakers_from_segments(
        [dict(word) for word in result.get("words") or []], segments
    )
    # Some verbose responses supply a transcript and words but no sentences.
    # Use the same exact spelling/coverage check as for a provider sentence.
    request_text = str(result.get("text") or "").strip() if not segments and words else ""
    if request_text:
        segments = [dict(start=0., end=limit - base, text=request_text)]

    def _word_text(word):
        return str(word.get("text") or word.get("word") or "")

    def _clamped(rel_start, rel_end, lo):
        start = max(lo, min(limit, base + float(rel_start)))
        end = min(limit, base + float(rel_end))
        if end <= start:
            raise ValueError("ASR interval outside the request")
        return start, end

    # 组 = [rel_start, rel_end, speaker, words, fallback_text, confidence]
    groups: list[list] = []
    source_by_group = {}
    owned = {}
    sentences_at = _sentences_at(segments)
    for index, word in enumerate(words):
        candidates = sentences_at(float(word['start']))
        if word.get('sentence_id') is not None and any(s.get('sentence_id') is not None for s in candidates):
            candidates = [s for s in candidates if s.get('sentence_id')==word['sentence_id']
                          and s.get('channel_id',0)==word.get('channel_id',0)]
        # speaker_id 0 is a real speaker (Qwen-Audio-3.1 numbers from 0), not "unknown".
        matching = [s for s in candidates if _normalize_speaker_id(word.get('speaker')) is not None
                    and _normalize_speaker_id(s.get('speaker')) == _normalize_speaker_id(word.get('speaker'))]
        if matching or candidates:
            owner = max(matching or candidates, key=lambda s: min(float(s['end']),float(word['end']))-max(float(s['start']),float(word['start'])))
            owned.setdefault(id(owner), []).append(word)
    from .provider_turns import split_long_turn
    sentences = [part for segment in segments
                 for part in split_long_turn(segment, owned.get(id(segment), []), _word_text)]
    words_of = {id(segment): own for segment, own in sentences}
    for segment, seg_words in sentences:
        seg_start = float(segment["start"])
        seg_end = float(segment["end"])
        seg_speaker = _normalize_speaker_id(segment.get("speaker"))
        if not seg_words:
            groups.append(
                [seg_start, seg_end, seg_speaker, [], segment.get("text", ""),
                 float(segment.get("confidence", 0.78))]
            )
            source_by_group[id(groups[-1])] = segment
            continue
        from .transcript_fidelity import transcript_spans
        source_text = str(segment.get('text') or '')
        spans = transcript_spans(source_text, [_word_text(w) for w in seg_words])
        # The provider sentence is authoritative. A partial/mismatched word
        # response must not silently replace it with a different transcript.
        if spans is None:
            groups.append([seg_start, seg_end, seg_speaker, [], source_text,
                           float(segment.get('confidence', 0.78))])
            source_by_group[id(groups[-1])] = segment
            continue
        current = None
        source_groups = []
        for word, span in zip(seg_words, spans):
            speaker = _normalize_speaker_id(word.get("speaker")) or seg_speaker
            if current is None or speaker != current[2]:
                current = [
                    float(word["start"]), float(word["end"]), speaker, [word],
                    "", float(segment.get("confidence", 0.78)),
                ]
                groups.append(current)
                source_by_group[id(current)] = segment
                source_groups.append((current, []))
            else:
                current[1] = max(current[1], float(word["end"]))
                current[3].append(word)
            if span is not None:
                source_groups[-1][1].append(span)
        for group_index, (group, positions) in enumerate(source_groups):
            if not positions:
                continue
            a = positions[0][0] if group_index else 0
            following = [s for _, values in source_groups[group_index + 1:] for s in values]
            b = following[0][0] if following else len(source_text)
            group[4] = source_text[a:b].strip()
    if not groups:
        current = None
        for word in words:
            speaker = _normalize_speaker_id(word.get("speaker"))
            if current is None or speaker != current[2]:
                current = [
                    float(word["start"]), float(word["end"]), speaker, [word],
                    "", float(word.get("confidence", 0.78)),
                ]
                groups.append(current)
            else:
                current[1] = max(current[1], float(word["end"]))
                current[3].append(word)
        if current is None:
            text = str(result.get("text") or "").strip()
            if content_only(text):
                return [{"start": base, "end": limit, "text": text}]
            return []

    rows = []
    floor = base
    from .transcript_fidelity import clean_transcript
    content_cursor = 0
    outside = []
    for index, group in enumerate(groups):
        rel_start, rel_end, speaker, group_words, fallback_text, confidence = group
        # A short final turn still belongs to this request, up to its exclusive end.
        if base + float(rel_start) >= limit:
            outside.append({"index": index, "reason": "outside_request"})
            continue
        start, end = _clamped(rel_start, rel_end, base)
        if end <= start:
            continue
        if group_words:
            # Bare words (e.g. MAI) need spaces; native subword tokens (Qwen)
            # do not. Prefer the exact original sentence/speaker slice.
            text = str(fallback_text) if fallback_text else clean_transcript(
                (''.join if result.get('timestamp_source') in {'qwen30_native', 'qwen31_native', 'qwen3_filetrans_native',
                                                                'qwen4_native'}
                 else _join_word_texts)(_word_text(w) for w in group_words))
            tokens = []
            for word in group_words:
                token_start, token_end = _clamped(
                    float(word["start"]), float(word["end"]), start
                )
                tokens.append(
                    {
                        "start": token_start,
                        "end": token_end,
                        "text": _word_text(word),
                        "confidence": float(word.get("confidence", confidence)),
                        **({"confidence_available": word["confidence_available"]}
                           if "confidence_available" in word else {}),
                    }
                )
            if fallback_text:
                from .transcript_fidelity import word_tokens
                tokens = word_tokens(text, tokens)
        else:
            text = str(fallback_text or "")
            tokens = []
        if not content_only(text):
            continue
        row = {
            "start": start,
            "end": end,
            "text": text,
            "confidence": float(confidence),
        }
        original = source_by_group.get(id(group), {})
        from ..subtitle_rules.text_rules import content_exact
        length = len(content_exact(text))
        row['provider_source'] = dict(
            **({"provider_confidence_present": original["confidence_available"]}
               if "confidence_available" in original else {}),
            confidence_available=bool(original.get('confidence_available', original.get('confidence') is not None)),
            confidence_source=original.get('confidence_source', 'provider_reported' if original.get('confidence') is not None else 'not_reported'),
            sentence_id=original.get('sentence_id'), channel_id=original.get('channel_id',0),
            raw_sentence_text=str(original.get('text') or fallback_text),
            content_start=content_cursor, content_end=content_cursor+length,
            index_unit='content_exact_unicode_codepoints', text_domain='provider_transcript', time_domain='source_seconds',
            request_offset=base, source_start=start, source_end=end,
            valid_word_times=[dict(start=base+float(w['start']),end=base+float(w['end']),
                text=_word_text(w)) for w in words_of.get(id(original), ())
                if (0 <= float(w['start']) < float(w['end'])
                    and start-.01 <= base+float(w['start']) < base+float(w['end']) <= end+.01)])
        content_cursor += length
        native_source = result.get('timestamp_source')
        if (original.get('timestamp_source') == 'request_bounds_coarse'
                or result.get('timing_granularity') == 'coarse' or (request_text and not tokens)):
            # A cumulative text-only final has no sentence clock. Keep the
            # submitted range and leave primary timing available to an aligner.
            row.update(timestamp_source='request_bounds_coarse', timing_precision='request',
                       native_timing_owner=False)
        elif native_source in {'qwen30_native', 'qwen31_native', 'qwen3_filetrans_native', 'qwen4_native', 'mosi_native'}:
            # Word rows carry provider word times; sentence rows only provider
            # segment bounds (never per-character timing).
            row['timestamp_source'] = native_source + ('_word' if tokens else '_sentence')
            row['native_timing_owner'] = True
            row['timing_precision'] = 'word' if tokens else 'segment'
        else:
            # What the provider actually returned (2026-10-14): word times,
            # segment bounds, or nothing but the request's own range.
            row['timing_precision'] = 'word' if tokens else ('segment' if segments and not request_text else 'request')
        if speaker:
            row["speaker"] = str(speaker)
        if tokens:
            row["tokens"] = tokens
        rows.append(row)
    if outside:
        if not rows:
            raise ValueError("All ASR segments start outside the request")
        import warnings
        rows[0]["provider_source"]["normalization_errors"] = outside
        warnings.warn(f"{len(outside)} ASR segment(s) outside the request", RuntimeWarning, stacklevel=2)
    return rows


class _AsrApiThrottle:
    """进程级自适应节流（四十四轮 429 根治）。

    OpenRouter 等网关按时间窗限流：4 路并发 × 亚秒级重试只会火上浇油。
    所有 ASR API 请求共用此节流器：
    - acquire()：请求前排队，保证全局最小请求间隔；
    - report_429()：指数抬高最小间隔（尊重 Retry-After），并给一段公共冷却；
    - report_success()：连续成功 20 次后间隔减半（限流窗口过去后自动提速）。
    """

    _MAX_INTERVAL = 6.0
    _COOLDOWN_BASE = 0.6

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._min_interval = 0.0
        self._next_allowed = 0.0
        self._success_streak = 0

    def acquire(self, check=None, deadline=None) -> None:
        while True:
            if check is not None:
                check()
            with self._lock:
                wait = self._next_allowed - time.monotonic()
                if wait <= 0:
                    self._next_allowed = time.monotonic() + self._min_interval
                    return
            time.sleep(min(wait, .5, max(0., deadline-time.monotonic()) if deadline is not None else .5))

    def report_429(self, retry_after: float = 0.0) -> None:
        with self._lock:
            self._min_interval = min(
                self._MAX_INTERVAL,
                max(self._min_interval * 2.0, self._COOLDOWN_BASE, float(retry_after or 0.0)),
            )
            self._success_streak = 0
            self._next_allowed = max(
                self._next_allowed,
                time.monotonic() + max(0.5, float(retry_after or 0.0)),
            )

    def report_success(self) -> None:
        with self._lock:
            self._success_streak += 1
            if self._min_interval > 0 and self._success_streak >= 20:
                self._min_interval /= 2.0
                self._success_streak = 0

    def snapshot(self) -> dict[str, float]:
        with self._lock:
            return {
                "min_interval": round(self._min_interval, 3),
                "success_streak": self._success_streak,
            }


_ASR_API_THROTTLE = _AsrApiThrottle()


def _retry_after_seconds(response) -> float:
    """解析 Retry-After 头（秒数或 HTTP 日期）；失败返回 0。"""
    try:
        raw = response.headers.get("Retry-After") or response.headers.get("retry-after")
    except Exception:
        return 0.0
    if not raw:
        return 0.0
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        pass
    try:
        from email.utils import parsedate_to_datetime

        target = parsedate_to_datetime(str(raw)).timestamp()
        return max(0.0, target - time.time())
    except Exception:
        return 0.0


def _mp3_upload_bytes(wav_data):
    """Use a seekable output so ffmpeg can finish the MP3 duration header."""
    import tempfile
    from shutil import which
    from ..system.platform_media import ffmpeg_tool
    tool = ffmpeg_tool()
    binary = str(tool) if tool.is_file() else which("ffmpeg")
    if binary:
        try:
            with tempfile.TemporaryDirectory(prefix="mai-audio-") as folder:
                target = Path(folder) / "audio.mp3"
                subprocess.run([binary, "-nostdin", "-v", "error", "-f", "wav", "-i", "pipe:0",
                                "-ar", "16000", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "64k",
                                str(target)], input=wav_data, capture_output=True, check=True, timeout=max(20, min(150, 10 + len(wav_data) / (32000 * 12))),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                return target.read_bytes()
        except (OSError, subprocess.SubprocessError):
            pass
    return None


class _MaiTransient(RuntimeError):
    """A request needs a smaller range before retrying."""


class _MaiOutage(RuntimeError):
    pass


class _MaiBatch:
    def __init__(self):
        import threading
        self.lock = threading.Lock()
        self.failed = set()
        self.reason = ""
        self.flying = 0
        self.serial = False
        self.turn = threading.Lock()

    def one_at_a_time(self):
        """Send the rest of the batch singly; True the first time."""
        with self.lock:
            first, self.serial = not self.serial, True
        return first

    def slot(self, check=lambda: None):
        """Around one HTTP request. Once ``serial``, a request waits its turn
        and for the requests sent before the switch to return."""
        from contextlib import contextmanager

        @contextmanager
        def held():
            alone = self.serial
            if alone:
                while not self.turn.acquire(timeout=.1):
                    check()
            try:
                while True:
                    with self.lock:
                        if not alone or not self.flying:
                            self.flying += 1
                            break
                    check()
                    time.sleep(.05)
                try:
                    yield
                finally:
                    with self.lock:
                        self.flying -= 1
            finally:
                if alone:
                    self.turn.release()
        return held()

    def check(self):
        with self.lock:
            if self.reason:
                raise _MaiOutage(self.reason)

    def observed(self, index, error=None):
        with self.lock:
            if error is None:
                self.failed.clear()
            else:
                self.failed.add(index)
                if len(self.failed) >= 3 and not self.reason:
                    self.reason = f"三个不同分片连续遇到上游错误，已停止派发：{error}"
        if error is not None:           # an answer that came is paid for: it goes on to be kept
            self.check()


# 2026-12-08: OpenRouter holds an estimate for every unfinished request. An
# account that can pay for the audio may still get HTTP 402 on the second
# parallel request: "would exceed your available credits given your current
# in-flight requests. Retry after in-flight requests settle". That is a
# concurrency limit, so the request is resent alone (waits in seconds).
_CREDIT_HOLD_RETRY_SECONDS = (0, 4, 10)


def _is_credit_hold(response) -> bool:
    if getattr(response, "status_code", 0) != 402:
        return False
    try:
        text = json.dumps(response.json())
    except Exception:
        text = str(getattr(response, "text", "") or "")
    return "in-flight" in text.lower()


def _save_api_evidence(root, name, value):
    # A diagnostic write can also fail after a successful, billable POST.
    from .speaker_evidence import save_speaker_evidence
    try:
        save_speaker_evidence(root, name, value)
    except (OSError, ValueError) as exc:
        import logging
        logging.getLogger(__name__).warning("ASR 诊断缓存未保存，继续处理当前响应：%s", exc)


def _transcription_answer(payload, protocol, seconds):
    """The text, sentences and words of one HTTP 200 body. Raises when it cannot be read."""
    from ..providers import mai_transcribe as mai
    if protocol == mai.AZURE_PROTOCOL:
        payload = mai.azure_to_verbose(payload)
    elif protocol == mai.VERCEL_PROTOCOL:
        payload = mai.vercel_to_verbose(payload)
    elif protocol not in {"openai_transcription", "azure_transcription", mai.OPENROUTER_PROTOCOL}:
        sentence = (payload.get("output") or {}).get("sentence")
        if isinstance(sentence, dict):
            # Ordinary Flash's channel_id is a physical channel,
            # never a person. Filetrans alone supplies speaker_id.
            return _filetrans_task_rows({"transcripts":[{"sentences":[
                {k:v for k,v in sentence.items() if k not in {"channel_id", "speaker_id"}}
            ]}]}, seconds)
        text = _qwen_api_text(payload)
        if text:
            return text
        raise RuntimeError("ASR API 返回成功，但没有识别文本。")
    segments = _extract_transcription_segments(payload)
    words = _extract_transcription_words(payload)
    if "text" in payload and not isinstance(payload["text"], str):
        raise ValueError("ASR API 返回的转写正文类型错误。")
    if not any(k in payload for k in ("text", "segments", "words")):
        raise ValueError("ASR API 没有返回任何转写字段。")
    # 无人声块（BGM/静音段是游戏素材常态）：空结果合法，不当失败重试。
    return {"text": payload.get("text", "").strip(), "segments": segments, "words": words}


def call_qwen_asr_api(audio, context, *, endpoint=None, requests_module=None):
    """Call DashScope or OpenAI-compatible ASR for one short 16 kHz mono chunk."""
    import requests as requests_package
    from twobyteasr.providers.llm_config import (
        qwen_asr_endpoint_from_settings,
        validate_qwen_asr_endpoint,
    )

    runtime_settings = _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
    endpoint = dict(endpoint or qwen_asr_endpoint_from_settings(runtime_settings))
    validate_qwen_asr_endpoint(endpoint)
    requests_module = requests_module or requests_package
    wav_data = _pcm16_wav_bytes(audio)
    from .asr_request_budget import AccountRefused, Exhausted, RequestBudget, ResponseUnusable, SubmissionUncertain
    from ..providers.account_refusal import account_refusal
    budget = endpoint.get("_chunk_budget")
    request_token = get_runtime_context().cancellation_token
    def check_request_cancelled(check_deadline=True):
        if check_deadline and budget is not None:
            budget.check_time()
        if request_token is not None:request_token.raise_if_cancelled()
        else:_raise_if_queue_cancelled()
    protocol = endpoint.get("protocol", "dashscope_multimodal")
    from ..providers.asr_language_control import policy as source_control, record_request
    control=source_control(endpoint,get_runtime_context().requested_language)
    request_language=endpoint.get('asr_request_language') if control['parameter_sent'] else None
    if request_language is None and control['parameter_sent']:request_language=control['request_language']
    record_run_event('asr_language_control',provider=endpoint.get('provider'),model=endpoint.get('model'),**control)
    # A prompt/context hint is different from native hotword biasing. Some
    # existing adapters carry no text context and must report that honestly.
    context_supported = protocol in {"openai_transcription", "azure_transcription", "dashscope_multimodal"}
    # 2026-10-25: MAI-Transcribe 2 through OpenRouter takes Azure's phraseList
    # (native keyword biasing). The cloud worker fills ``azure_phrases``.
    # 2026-12-04: also Azure Speech and the Vercel AI Gateway (MAI-Transcribe 2.5).
    from ..providers import mai_transcribe as mai
    mai_phrases = (list(endpoint.get("azure_phrases") or [])
                   if protocol in {"openrouter_verbose_json", mai.AZURE_PROTOCOL, mai.VERCEL_PROTOCOL} else [])
    record_run_event("asr_terminology_input", backend="api", model=endpoint.get("model", ""),
        method="native_phrase_list" if mai_phrases else "context_hint" if context_supported else "unsupported",
        native_hotwords=bool(mai_phrases), native_terms=len(mai_phrases),
        context_sent=bool(context_supported and context),
        **(_qwen_context_receipt(context) if context_supported else {
            "prompt_version": "unsupported-context", "context_sha256": "", "content_scene": {}}))
    from .speaker_evidence import public_request
    evidence_root = endpoint.get("audit_root", "")
    request_id = str(endpoint.get("audit_request", "request"))
    if protocol == "dashscope_multimodal":
        data_uri = "data:audio/wav;base64," + base64.b64encode(wav_data).decode("ascii")
        # 三十九轮：按 Qwen-ASR API 参考修正 asr_options——官方字段仅
        # language/enable_itn；enable_lid 是文档外参数（DashScope 会忽略，
        # 同步协议响应本就无时间戳/说话人，见 plan 三十九轮 Findings）。
        body = {
            "model": endpoint["model"],
            "input": {
                "messages": [
                    {"role": "system", "content": [{"text": context}]},
                    {"role": "user", "content": [{"audio": data_uri}]},
                ]
            },
            "parameters": {
                "asr_options": {
                    "enable_itn": True,
                    **({'language':request_language} if request_language else {}),
                }
            },
        }
    last_error = None
    is_multipart = protocol in {"openai_transcription", "azure_transcription"}
    # 三十七轮：OpenRouter JSON input_audio 通道（用户主动选择）——
    # verbose_json + segment/word 粒度 + Azure diarization，MAI-Transcribe-2
    # 返回字级时间戳（word: {word, start, end}），官方 STT 文档口径。
    is_openrouter_json = protocol == "openrouter_verbose_json"
    # 2026-12-04: MAI-Transcribe through Azure Speech fast transcription and
    # the Vercel AI Gateway transcription route (twobyteasr.providers.mai_transcribe).
    is_azure_speech = protocol == mai.AZURE_PROTOCOL
    is_vercel = protocol == mai.VERCEL_PROTOCOL
    is_mai_direct = is_azure_speech or is_vercel
    is_transcription = is_multipart or is_openrouter_json or is_mai_direct
    fast_mai = mai.uses_fast_requests(endpoint)
    seconds = len(audio) / AUDIO_SAMPLE_RATE
    repair = bool(endpoint.get("language_guard_repair"))
    long_mai = fast_mai and seconds > 360 and not repair
    split_upload = long_mai or bool(endpoint.get("_mai_split_child"))
    # Keep retry payloads bounded when the encoder is missing or rejects a long upload.
    use_mp3 = fast_mai and not repair and (is_openrouter_json or (is_mai_direct and seconds >= 30))
    compressed = _mp3_upload_bytes(wav_data) if use_mp3 else None
    # Azure takes the same range as WAV (250 MB); the gateways do not.
    if long_mai and use_mp3 and not compressed and not is_azure_speech:
        raise _MaiTransient("MP3 编码失败")
    audio_format = "mp3" if compressed else "wav"
    audio_data = compressed or wav_data
    audio_b64 = base64.b64encode(audio_data).decode("ascii") if is_openrouter_json or is_vercel else None
    speaker_limit_ok = mai.speaker_limit(endpoint.get("expected_speakers")) is not None
    split_on_refusal = long_mai and is_mai_direct and seconds > mai.SPLIT_ON_REFUSAL_SECONDS
    # 三十五轮：verbose_json 换取 segment/word 级时间戳（MAI-Transcribe-2 等），
    # 服务商拒收时同轮降级 json；降级记忆跨重试保留。
    verbose_ok = is_transcription
    granularities_ok = is_openrouter_json
    provider_ok = is_openrouter_json
    phrases_ok = bool(mai_phrases)

    def _openrouter_body(
        with_granularities: bool, with_verbose: bool, with_provider: bool = True
    ) -> dict:
        payload = {
            "model": endpoint["model"],
            "input_audio": {
                "data": audio_b64,
                "format": audio_format,
            },
            "response_format": "verbose_json" if with_verbose else "json",
        }
        if request_language:
            payload['language'] = request_language
        if with_granularities:
            payload["timestamp_granularities"] = ["segment", "word"]
        if with_provider:
            # Azure Fast Transcription 官方参数（provider.options.azure 原样转发）：
            # transcribeStyle clean|verbatim，官方默认 verbatim——我们要 clean 必须
            # 显式传（三十九轮）。diarization 见三十七轮。2026-10-25 实测：
            # transcribeStyle 要放在 enhancedMode.modelOptions 里才生效（微软
            # MAI-Transcribe 文档的写法；放在顶层 modelOptions 时 clean 与
            # verbatim 结果完全相同），phraseList.phrases 放在顶层。
            azure = {
                "diarization": mai.diarization_options(endpoint, with_speaker_limit=speaker_limit_ok),
                "enhancedMode": {
                    "modelOptions": {
                        "transcribeStyle": str(endpoint.get("style") or "clean"),
                    },
                },
            }
            if phrases_ok:
                azure["phraseList"] = {"phrases": mai_phrases}
            payload["provider"] = {"options": {"azure": azure}}
        return payload

    def _post_openrouter(
        with_granularities: bool, with_verbose: bool, with_provider: bool = True
    ):
        body = _openrouter_body(with_granularities, with_verbose, with_provider)
        record_request(endpoint, body)
        _save_api_evidence(evidence_root, f"{request_id}-sent-{time.time_ns()}",
            public_request(endpoint, audio_format=audio_format, audio_base64_chars=len(audio_b64),
                           **{k:v for k,v in body.items() if k != "input_audio"}))
        if gate is not None:
            gate.check()
        from contextlib import nullcontext
        read_timeout = max(100, min(240, 60 + seconds / 8)) if fast_mai else 180
        with gate.slot(check_request_cancelled) if gate is not None else nullcontext():
            return post(
                endpoint["url"],
                headers={
                    "Authorization": f"Bearer {endpoint['api_key']}",
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=(15, read_timeout),
            )

    mai_locale_ok = True
    mai_extras_ok = True

    def _post_mai_direct(with_phrases: bool, with_locale: bool, with_extras: bool):
        options = dict(phrases=mai_phrases, language=request_language, with_phrases=with_phrases,
                       with_locale=with_locale, with_extras=with_extras, with_speaker_limit=speaker_limit_ok)
        if is_azure_speech:
            definition = mai.azure_definition(endpoint, **options)
            record_request(endpoint, definition)
            _save_api_evidence(evidence_root, f"{request_id}-sent-{time.time_ns()}",
                public_request(endpoint, definition=definition))
            return post(
                endpoint["url"],
                headers={"Ocp-Apim-Subscription-Key": endpoint["api_key"]},
                files={"audio": (("chunk.mp3", compressed, "audio/mpeg") if audio_format == "mp3"
                                 else ("chunk.wav", wav_data, "audio/wav")),
                       "definition": (None, mai.definition_json(definition), "application/json")},
                timeout=(20, max(180, min(300, 60 + seconds / 5))),
            )
        body = mai.vercel_body(endpoint, audio_b64, **options)
        body["mediaType"] = "audio/mpeg" if audio_format == "mp3" else "audio/wav"
        record_request(endpoint, body["providerOptions"])
        _save_api_evidence(evidence_root, f"{request_id}-sent-{time.time_ns()}",
            public_request(endpoint, **{k: v for k, v in body.items() if k != "audio"}))
        read_timeout = max(120, min(240, 60 + seconds / 8)) if fast_mai else 180
        return post(endpoint["url"], headers=mai.vercel_headers(endpoint), json=body,
                    timeout=(15, read_timeout))

    # 四十四轮：429/5xx 重试从 3 次亚秒退避改为 6 次指数退避（1.5→20s 封顶，
    # 尊重 Retry-After），且全部请求过进程级自适应节流器——并发下也不会
    # 在限流窗口内连环撞墙（用户实录 590 块大面积 429 根因）。
    bounded = fast_mai
    if budget is None:
        budget = RequestBudget.mai() if bounded else RequestBudget()
    def post(*args, timeout, **kwargs):
        is_real_requests = (requests_module is requests_package and requests_module.post is requests_package.api.post)
        if is_real_requests:
            from ..providers import cloud_http_post
        timeout = budget.timeout(timeout)  # refusal here is before dispatch
        mark = endpoint.get("_before_chunk_post")
        clear = endpoint.get("_chunk_refused")
        if mark:
            mark()
        try:
            if is_real_requests:
                response = cloud_http_post.post(
                    *args, budget=budget, check=check_request_cancelled, timeout=timeout, **kwargs)
            else:
                response = requests_module.post(*args, timeout=timeout, **kwargs)
        except requests_package.ConnectTimeout:
            if clear:
                clear()
            raise  # the connection was never established
        except (Exhausted, requests_package.Timeout, TimeoutError) as exc:
            raise SubmissionUncertain("请求已超时，服务端可能已受理，不自动重发") from exc
        except (requests_package.ConnectionError, requests_package.exceptions.ChunkedEncodingError,
                ConnectionResetError, BrokenPipeError) as exc:
            raise SubmissionUncertain("传输中断，服务端可能已受理，不自动重发") from exc
        if response.status_code in (408, 504):
            raise SubmissionUncertain(f"HTTP {response.status_code} 超时，服务端可能已受理，不自动重发")
        if clear and response.status_code != 200:
            clear()
        return response
    gate = endpoint.get("_mai_batch")
    attempts = 1 if repair else (4 if bounded else 6)
    transient = 0
    credit_holds = 0
    bounded_non_transport_failures = 0
    for_index = endpoint.get("language_request_index", 0)
    for attempt in range(attempts):
        is_transport_error = False
        check_request_cancelled()
        if gate is not None:
            gate.check()
        _ASR_API_THROTTLE.acquire(check_request_cancelled, budget.deadline)
        _save_api_evidence(evidence_root, f"{request_id}-attempt{attempt}-request",
            public_request(endpoint, audio_seconds=len(audio)/AUDIO_SAMPLE_RATE, audio_format=audio_format,
                response_format="verbose_json" if verbose_ok else "json",
                timestamp_granularities=["segment","word"] if is_openrouter_json and granularities_ok else [],
                diarization_requested=bool((is_openrouter_json and provider_ok) or (is_mai_direct and mai_extras_ok))))
        response = None
        try:
            if is_mai_direct:
                response = _post_mai_direct(phrases_ok, mai_locale_ok, mai_extras_ok)
                if split_on_refusal and response.status_code == 400:
                    raise _MaiTransient("HTTP 400：整段没有被接受，切开再传")
                if not repair and response.status_code == 400 and speaker_limit_ok:
                    speaker_limit_ok = False
                    response = _post_mai_direct(phrases_ok, mai_locale_ok, mai_extras_ok)
                # Older endpoints may also reject phrases, locales or diarization.
                if not repair and response.status_code == 400 and phrases_ok:
                    phrases_ok = False
                    response = _post_mai_direct(False, mai_locale_ok, mai_extras_ok)
                if not repair and response.status_code == 400 and mai_locale_ok and request_language:
                    mai_locale_ok = False
                    response = _post_mai_direct(False, False, mai_extras_ok)
                if not repair and response.status_code == 400 and mai_extras_ok:
                    mai_extras_ok = False
                    response = _post_mai_direct(False, False, False)
            elif is_openrouter_json:
                response = _post_openrouter(granularities_ok, verbose_ok, provider_ok)
                if not repair and response.status_code == 400 and speaker_limit_ok:
                    speaker_limit_ok = False
                    response = _post_openrouter(granularities_ok, verbose_ok, provider_ok)
                # 400 降级链：撤短语列表 → 撤时间戳粒度 → 撤 verbose_json → 撤
                # provider 路由项（diarization/transcribeStyle 被拒时的最终兜底）。
                if not bounded and not repair and response.status_code == 400 and phrases_ok:
                    phrases_ok = False
                    response = _post_openrouter(granularities_ok, verbose_ok, provider_ok)
                if not bounded and not repair and response.status_code == 400 and granularities_ok:
                    granularities_ok = False
                    response = _post_openrouter(False, verbose_ok, provider_ok)
                if not bounded and not repair and response.status_code == 400 and verbose_ok:
                    verbose_ok = False
                    response = _post_openrouter(False, False, provider_ok)
                if not bounded and not repair and response.status_code == 400 and provider_ok:
                    provider_ok = False
                    response = _post_openrouter(False, False, False)
                while (not repair and credit_holds < len(_CREDIT_HOLD_RETRY_SECONDS)
                       and _is_credit_hold(response)):
                    delay_seconds = _CREDIT_HOLD_RETRY_SECONDS[credit_holds]
                    credit_holds += 1
                    if gate is not None and gate.one_at_a_time():
                        print("   [提示] OpenRouter 的可用额度不够同时预扣多个请求，"
                              "改为逐个发送，会慢一些。", flush=True)
                    record_run_event("asr_request_retry", backend="api", model=endpoint.get("model", ""),
                                     request=request_id, attempt=credit_holds,
                                     max_attempts=len(_CREDIT_HOLD_RETRY_SECONDS),
                                     delay_seconds=delay_seconds,
                                     reason="OpenRouter 额度被其他未完成的请求占用，等它们结束后单独重发")
                    until = time.monotonic() + delay_seconds
                    while time.monotonic() < until:
                        check_request_cancelled();time.sleep(min(.1, max(0., until - time.monotonic())))
                    response = _post_openrouter(granularities_ok, verbose_ok, provider_ok)
            elif is_multipart:
                response_format = "verbose_json" if verbose_ok else "json"
                data = {"prompt": context[:MULTIPART_PROMPT_CHARS], "response_format": response_format}
                if request_language:data['language']=request_language
                headers = (
                    {"api-key": endpoint["api_key"]}
                    if protocol == "azure_transcription"
                    # Azure OpenAI 部署式转写：模型由 URL 里的部署名决定，
                    # 鉴权用 api-key 头（三十二轮：MAI-Transcribe-2 的 Azure 通道）。
                    else {"Authorization": f"Bearer {endpoint['api_key']}"}
                )
                if protocol == "openai_transcription":
                    data["model"] = endpoint["model"]
                record_request(endpoint, data)
                response = post(
                    endpoint["url"],
                    headers=headers,
                    files={"file": ("chunk.wav", wav_data, "audio/wav")},
                    data=data,
                    timeout=(10, 180),
                )
                if not repair and response.status_code == 400 and verbose_ok:
                    verbose_ok = False
                    record_request(endpoint, data)
                    response = post(
                        endpoint["url"],
                        headers=headers,
                        files={"file": ("chunk.wav", wav_data, "audio/wav")},
                        data={**data, "response_format": "json"},
                        timeout=(10, 180),
                    )
            else:
                record_request(endpoint, body.get('parameters', {}).get('asr_options', {}))
                response = post(
                    endpoint["url"],
                    headers={
                        "Authorization": f"Bearer {endpoint['api_key']}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                    timeout=(10, 180),
                )
            # Do not throw away a successful response that crossed the deadline
            # on its way back from the transport process.
            if response.status_code != 200 or not endpoint.get("_before_chunk_post"):
                check_request_cancelled(check_deadline=response.status_code != 200)
            try:
                from ..providers.response_json import http_json
                payload = http_json(response)
            except ValueError:
                # Azure / gateway errors are sometimes plain text (HTML 413, 502).
                if response.status_code == 200:
                    raise
                payload = {"message": str(getattr(response, "text", "") or "")[:300]}
            _save_api_evidence(evidence_root, f"{request_id}-attempt{attempt}-raw", payload)
            if response.status_code == 200:
                if gate is not None:
                    gate.observed(for_index)
                _ASR_API_THROTTLE.report_success()
                from ..providers.api_usage import record_api_call
                record_api_call(stage="asr", provider=endpoint.get("provider", ""), model=endpoint.get("model", ""),
                                usage=payload.get("usage") if isinstance(payload, dict) else None,
                                request_mode=protocol)
                return _transcription_answer(payload, protocol, seconds)
            code = str(payload.get("code", "") or "")
            message = str(payload.get("message", "") or response.reason or "未知错误")
            if isinstance(payload, dict) and payload.get("error"):
                code, message = mai.error_message(payload, message)
            if is_openrouter_json and _is_credit_hold(response):
                message = ("OpenRouter 的可用额度不够预扣这一个请求：已等其他请求结束并单独重发 "
                           f"{credit_holds} 次，仍被拒绝。请到 OpenRouter 充值，或放宽这把 API Key 的额度上限；"
                           f"同一账户有别的程序在用时也会占用额度。服务商原话：{message}")
            last_error = RuntimeError(
                f"ASR API 请求失败（HTTP {response.status_code} / {code or 'no-code'}）：{message}"
            )
            status = response.status_code
            if not bounded and (refused := account_refusal(last_error)):
                raise AccountRefused(refused, last_error)
            if bounded and not repair and (status in {408, 413, 504}
                    or (split_upload and status in {500, 502, 503})
                    or (long_mai and audio_format == "mp3"
                        and status in ({400} if is_azure_speech else {400, 415, 422}))):
                raise _MaiTransient(last_error)
            if bounded and status in {500, 502, 503}:
                transient += 1
                if gate is not None and is_openrouter_json:
                    gate.observed(for_index, last_error)
            if bounded:
                bounded_non_transport_failures += 1
            format_error = bounded and audio_format == "mp3" and status in {400, 415, 422, 500, 502}
            if response.status_code == 429:
                _ASR_API_THROTTLE.report_429(_retry_after_seconds(response))
            if not format_error and response.status_code not in {429, 500, 502, 503, 504}:
                break
        except (CancelledError, Exhausted, _MaiOutage, _MaiTransient, AccountRefused):
            raise
        except Exception as exc:
            if response is not None and response.status_code == 200:
                raise ResponseUnusable(exc) from exc
            if bounded and response is None and not isinstance(exc, requests_package.ConnectTimeout):
                raise SubmissionUncertain("没有可核对的服务端回执，不自动重发") from exc
            last_error = exc
            is_timeout = bounded and isinstance(exc, (requests_package.Timeout, TimeoutError))
            is_transport_error = (
                isinstance(
                    exc,
                    (
                        requests_package.exceptions.SSLError,
                        requests_package.exceptions.ConnectionError,
                        requests_package.exceptions.ChunkedEncodingError,
                        ConnectionResetError,
                        BrokenPipeError,
                    ),
                )
                and not isinstance(exc, requests_package.Timeout)
            )
            format_error = is_timeout and audio_format != "wav"
            if is_timeout:
                last_error = RuntimeError(f"上游请求超时：{exc}")
                if split_upload:
                    raise _MaiTransient(last_error) from exc
                transient += 1
                bounded_non_transport_failures += 1
                if gate is not None:
                    gate.observed(for_index, f"timeout: {exc}")
            elif split_upload and is_transport_error and attempt + 1 == attempts:
                raise _MaiTransient(last_error) from exc
            elif bounded and not is_transport_error:
                bounded_non_transport_failures += 1
        if bounded and transient >= 2:
            raise _MaiTransient(str(last_error))
        if bounded and not is_transport_error and not format_error and bounded_non_transport_failures >= 2:
            break
        if format_error and attempt + 1 < attempts:
            audio_format = "wav"
            audio_b64 = base64.b64encode(wav_data).decode("ascii")
            record_run_event("asr_request_retry", backend="api", request=request_id, attempt=attempt+1,
                             max_attempts=attempts, delay_seconds=0, reason=f"{last_error}，改用 PCM WAV")
            continue
        if attempt + 1 < attempts:
            # 2026-10-15: retries reach the progress page, not only the log.
            delay_seconds = (
                min(4.0, 0.8 * (2 ** attempt))
                if (bounded and is_transport_error)
                else min(20.0, 1.5 * (2 ** attempt))
            )
            record_run_event("asr_request_retry", backend="api", model=endpoint.get("model", ""),
                             request=request_id, attempt=attempt + 1, max_attempts=attempts,
                             delay_seconds=round(delay_seconds, 1),
                             reason=str(last_error or "")[:160])
            until=time.monotonic()+delay_seconds
            while time.monotonic()<until:
                check_request_cancelled();time.sleep(min(.1,max(0.,until-time.monotonic())))
    raise RuntimeError(str(last_error or "ASR API 请求失败。"))


def _transcribe_api_owned(audio_path, chunks, *, publish_primary=False):
    from ..providers.asr_api_process import transcribe
    return transcribe(audio_path,chunks,publish_primary=publish_primary)


def _transcribe_qwen_api(audio_path, chunks, *, publish_primary=False, _endpoint=None, _context=None):
    from twobyteasr.providers.llm_config import asr_api_display, qwen_asr_endpoint_from_settings

    runtime_settings = _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
    endpoint = dict(_endpoint or qwen_asr_endpoint_from_settings(runtime_settings))
    from .speaker_evidence import scope_request_speakers
    film = None
    if not endpoint.get("audit_root") and os.path.isfile(audio_path):
        film = media_cache_context(audio_path)
        endpoint["audit_root"] = str(Path(film["cache_dir"]) / "speaker-evidence")
    endpoint.setdefault("audit_root", "")
    _save_api_evidence(endpoint["audit_root"], "request-ranges",
        [{"request":i,"start":c["start"],"end":c["end"],"samples":len(c["audio"][0])} for i,c in enumerate(chunks)])
    def normalize(result, index, bounds=None, scope=None):
        # Empty paid answers are evidence, not proof that the range was silent.
        # Pass the original bounds to the same coverage check as native Flash.
        window = bounds if bounds is not None else chunks[index]
        if isinstance(result, dict):
            rows = _api_transcription_rows(result, window)
            if rows:
                rows = scope_request_speakers(rows, index if scope is None else scope,
                                              len(chunks) + int(scope is not None))
        else:
            rows = ([dict(start=window["start"], end=window["end"], text=result)]
                    if isinstance(result, str) and content_only(result) else [])
        if not rows:
            rows = [failed_gap(window["start"], window["end"], index, len(chunks),
                               endpoint.get("provider") or "api", "provider_no_words")]
        if bounds is None:
            _save_api_evidence(endpoint["audit_root"], f"chunk{index}-normalized", rows)
        return rows

    display = asr_api_display(endpoint)
    context = _context if _context is not None else build_qwen_asr_context(audio_path)
    from ..providers.audio_request_ranges import quietest_cut
    from ..providers.mai_transcribe import OPENROUTER_PROTOCOL, uses_fast_requests
    workers = max(1, min(6, int(CLOUD_BATCH_WORKERS), len(chunks)))
    if uses_fast_requests(endpoint) and int(CLOUD_BATCH_WORKERS) > 1:
        workers = min(6, len(chunks))
    started = time.perf_counter()
    results = [None] * len(chunks)
    print(f"   使用 {display}，{workers} 路并发转写短块...")
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="qwen-asr-api")
    from .asr_progress import PrimaryProgress
    progress = PrimaryProgress(audio_path,len(chunks),publish_primary=publish_primary)
    bounded = uses_fast_requests(endpoint) and not endpoint.get("language_guard_repair")
    batch = _MaiBatch() if bounded and endpoint.get("protocol") == OPENROUTER_PROTOCOL else None

    from .asr_request_budget import (AccountRefused, RequestBudget, ResponseUnusable, SubmissionUncertain,
                                     gap as failed_gap)
    recovery_budgets = {}
    unusable = {}
    no_replay = set()
    use_saved = not getattr(get_runtime_context(), "force_refresh_api_cache", False)
    from .paid_asr_cache import PaidChunks, one_at_a_time
    # 2026-12-12: every service sent in short pieces keeps what it has paid for, not only MAI. A run
    # that stops half way used to send (and pay for) its finished pieces again. Only beside the
    # recording's own cache: a sound without one (a connection test) must really be sent.
    paid = None
    if bounded or endpoint.get("audit_root"):
        from .film_cache import earlier_wordings
        paid = PaidChunks(endpoint.get("audit_root") or CACHE_ROOT, endpoint, context,
                          get_runtime_context().requested_language, earlier=earlier_wordings(context, film),
                          same_account=False, **({} if bounded else dict(name='paid-v1')))

    def save_paid(address, **value):
        if paid is None:
            return False
        try:
            paid.save(address, **value)
        except (OSError, ValueError) as exc:
            import logging
            logging.getLogger(__name__).warning("分段结果缓存未保存，继续使用本次结果：%s", exc)
            try:
                paid.save_alternate(address, **value)
            except (OSError, ValueError) as other:
                logging.getLogger(__name__).warning("备用缓存写入失败，保留待核对标记：%s", other)
                return False
        return True

    def fetch(path, samples, options):
        from ..storage.atomic_files import whole_value
        if paid is None:
            return whole_value(call_qwen_asr_api(samples, context, endpoint=options))
        pending = paid.unresolved(path)
        if pending and use_saved:
            # An answer that did arrive, and that an earlier version could not read, is already paid for.
            received = paid.received(path, options["audit_request"])
            if received is not None:
                try:
                    answer = whole_value(_transcription_answer(
                        received, options.get("protocol", "dashscope_multimodal"), len(samples) / AUDIO_SAMPLE_RATE))
                except Exception as exc:
                    if not options.get("_restart_terminal"):
                        raise ResponseUnusable(exc) from exc
                else:
                    record_run_event("mai_paid_chunk_reused", request=options["audit_request"])
                    save_paid(path, response=answer)
                    return answer
        if pending and not options.get("_restart_terminal") and not (not use_saved and paid.read(path)):
            raise SubmissionUncertain("上次分片是否已受理未知，未重复发送。请先核对用量。")

        def reserve():
            try:
                paid.reserve(path, options["audit_request"])
            except (OSError, ValueError) as exc:
                raise SubmissionUncertain("无法保存分片提交记录，已停止发送。") from exc

        options = dict(options, _before_chunk_post=reserve,
                       _chunk_refused=None if pending else lambda: paid.release(path))
        try:
            answer = whole_value(call_qwen_asr_api(samples, context, endpoint=options))
        except SubmissionUncertain:
            if not paid.unresolved(path):
                reserve()
            raise
        save_paid(path, response=answer)
        return answer

    def request_chunk(index, chunk, sweep=None):
        options = {**endpoint, "audit_request": f"chunk{index}", "language_request_index": index}
        # Children and all retries share the parent's elapsed and POST limits.
        if sweep is None:
            options["_chunk_budget"] = RequestBudget.mai() if bounded else RequestBudget()
        else:
            options.update(_chunk_budget=recovery_budgets[index], audit_request=f"chunk{index}-retry{sweep}")
        if batch is not None:
            options["_mai_batch"] = batch
        audio = chunk["audio"][0]

        def send(lo, hi, node=0, depth=0):
            _raise_if_queue_cancelled()
            name = options["audit_request"] if not depth else f"chunk{index}-split{node}"
            scoped_options = {**options, "audit_request": name}
            if depth:
                scoped_options["_mai_split_child"] = True
            path = paid.path(audio[lo:hi], index, chunk["start"], chunk["end"], lo, hi) if paid else None
            with one_at_a_time(path, _raise_if_queue_cancelled):
                saved = paid.read(path) if path is not None and use_saved else {}
                cut = saved.get("split")
                if cut is not None and not (type(cut) is int and lo < cut < hi and depth < 2):
                    raise SubmissionUncertain("分片记录无效，未重复提交。")
                if "response" in saved:
                    result = saved["response"]
                    record_run_event("mai_paid_chunk_reused", request=name)
                elif cut is None:
                    try:
                        result = fetch(path, audio[lo:hi], scoped_options)
                    except _MaiTransient as exc:
                        if not bounded or depth >= 2 or hi - lo < 180 * AUDIO_SAMPLE_RATE:
                            raise
                        middle = (lo + hi) // 2
                        radius = min(20 * AUDIO_SAMPLE_RATE, (hi - lo) // 8)
                        cut = int(quietest_cut(audio, middle - radius, middle + radius, middle))
                        if not save_paid(path, split=cut):
                            raise RuntimeError("无法保存分片位置，未发送子分片。") from exc
                        record_run_event("asr_request_split", backend="api", request=name,
                            split_seconds=chunk["start"] + cut / AUDIO_SAMPLE_RATE, reason=str(exc)[:160])
            # A child failure is not a reason to split its parent a second time.
            # Commit the plan under the parent lease, but never nest the leases.
            if cut is not None:
                return (send(lo, cut, 2 * node + 1, depth + 1)
                        + send(cut, hi, 2 * node + 2, depth + 1))
            if not depth:
                return result
            bounds = dict(start=chunk["start"] + lo / AUDIO_SAMPLE_RATE,
                          end=chunk["start"] + hi / AUDIO_SAMPLE_RATE)
            # Reserve six deterministic child IDs per parent. A retry cannot
            # collide with a primary scope or another parent's children.
            scope = len(chunks) + index * 6 + node - 1
            return normalize(result, index, bounds, scope)

        return send(0, len(audio))

    rate_limited = False
    failed_indices: set[int] = set()
    split_failures = {}
    refused = None
    try:
        iterator = iter(enumerate(chunks))
        futures = {}
        def submit_next():
            if refused is not None:
                return                  # the pieces already on their way still come back and are kept
            if batch is not None:
                batch.check()
            item = next(iterator, None)
            if item is None:return
            index, chunk = item
            future = pool.submit(request_chunk, index, chunk)
            futures[future] = index
            return future
        for _ in range(workers):submit_next()
        # 轮询完成（与 run_parallel_stages 同款）：as_completed 的迭代本身
        # 会阻塞等待下一个 future，取消检查永远执行不到；这里在每轮等待
        # 前先检查取消，用户取消后 50ms 内即退出。
        pending = set(futures)
        while pending:
            _raise_if_queue_cancelled()
            done = {future for future in pending if future.done()}
            if not done:
                time.sleep(0.05)
                continue
            for future in done:
                pending.discard(future)
                index = futures.pop(future)
                if batch is not None:
                    batch.check()
                try:
                    result = future.result()
                    next_future = submit_next()
                    if next_future is not None:pending.add(next_future)
                except CancelledError:
                    raise
                except _MaiTransient as exc:
                    # Leave successful or still-recovering ranges alone.
                    # Keep the job incomplete if this range cannot be recovered.
                    split_failures[index] = str(exc)
                    next_future = submit_next()
                    if next_future is not None:
                        pending.add(next_future)
                    continue
                except Exception as exc:
                    if bounded:
                        where = f"{display} 分片 {index + 1}/{len(chunks)}"
                        if isinstance(exc, ResponseUnusable):
                            raise ResponseUnusable(exc.reason, where) from exc
                        error = SubmissionUncertain if isinstance(exc, SubmissionUncertain) else RuntimeError
                        raise error(f"{where} 失败：{exc}") from exc
                    if isinstance(exc, AccountRefused):
                        refused = refused or exc
                        continue
                    next_future = submit_next()
                    if next_future is not None:pending.add(next_future)
                    if "HTTP 429" in str(exc):
                        rate_limited = True
                    failed_indices.add(index)
                    if isinstance(exc, SubmissionUncertain):
                        no_replay.add(index)
                    if isinstance(exc, ResponseUnusable):
                        unusable[index] = exc
                    print(f"      [警告] {display} 短块 {index + 1}/{len(chunks)} 失败：{exc}")
                    continue
                failed_indices.discard(index)
                if bounded and isinstance(result, list):
                    results[index] = result
                    _save_api_evidence(endpoint["audit_root"], f"chunk{index}-normalized", result)
                    progress.complete(index, result)
                    continue
                results[index] = normalize(result, index)
                progress.complete(index, results[index])
    except BaseException as exc:
        if batch is not None:
            with batch.lock:
                batch.reason = batch.reason or str(exc) or "识别已取消"
            if not isinstance(exc, CancelledError):
                record_run_event("asr_batch_stopped", backend="api", reason=batch.reason)
        # P1-5：取消路径不等待在途 HTTP 请求（不再因 with 语义的
        # shutdown(wait=True) 阻塞最长 180 秒）。worker task
        # （call_qwen_asr_api）是纯 HTTP+返回值、无副作用——已发出的
        # 请求继续执行（同步 requests 不可硬取消，可能仍产生 API 费用），
        # 其迟到结果不会进入结果表（coordinator 已退出收集循环）；
        # 未开始执行的 future 被 cancel_futures 取消，不再发起新请求。
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    else:
        pool.shutdown(wait=True)
    def stop_refused():
        from ..providers.account_refusal import stopped_message
        record_run_event("asr_batch_stopped", backend="api", reason=str(refused))
        done = sum(index not in failed_indices for index in progress.completed)
        raise AccountRefused(refused.kind, f"{display}：" + stopped_message(refused.kind, done, len(chunks), refused))

    if refused is not None:
        stop_refused()
    if split_failures:
        _save_api_evidence(endpoint["audit_root"], "failed-request-ranges",
            [dict(request=i, start=chunks[i]["start"], end=chunks[i]["end"], reason=split_failures[i][:160])
             for i in sorted(split_failures)])
        first = min(split_failures)
        raise RuntimeError(f"{display} 分片 {first + 1}/{len(chunks)} 拆分后仍失败：{split_failures[first]}")
    # 四十四轮：失败块补扫轮——主扫失败的块不再直接丢弃（字幕出空洞），
    # 串行重试至多 4 轮。此时节流器已被 429 抬高间隔，串行+节流=温和重放。
    for sweep in range(0 if bounded or endpoint.get('language_guard_repair') else 4):
        if not failed_indices:
            break
        _raise_if_queue_cancelled()
        pending_retry = sorted(i for i in failed_indices - no_replay
                               if i not in recovery_budgets or not recovery_budgets[i].exhausted())
        if not pending_retry:
            break
        print(
            f"   [补扫 {sweep + 1}/4] {display}：重试 {len(pending_retry)} 个失败短块"
            "（限流退避后串行重放）…"
        )
        record_run_event("asr_retry_sweep", backend="api", model=endpoint.get("model", ""),
                         sweep=sweep + 1, max_sweeps=4, chunks=len(pending_retry), total_batches=len(chunks))
        for index in pending_retry:
            _raise_if_queue_cancelled()
            # Allocate when this range reaches the front of the serial recovery queue.
            if index not in recovery_budgets:
                recovery_budgets[index] = RequestBudget.recovery()
            try:
                result = request_chunk(index, chunks[index], sweep)
            except CancelledError:
                raise
            except AccountRefused as exc:
                refused = exc
                stop_refused()
            except Exception as exc:
                if isinstance(exc, SubmissionUncertain):
                    no_replay.add(index)
                if isinstance(exc, ResponseUnusable):
                    unusable[index] = exc
                print(f"      [警告] {display} 短块 {index + 1}/{len(chunks)} 重试失败：{exc}")
                continue
            failed_indices.discard(index)
            results[index] = normalize(result, index)
            # A recovered chunk shows at once instead of after the last sweep.
            progress.complete(index, results[index])
    if len(no_replay) > len(unusable):
        print(f"   [提示] {len(no_replay) - len(unusable)} 个短块超时后未重发，服务端可能已受理；手动重跑前请核对用量。")
    if unusable:
        print(f"   [提示] {len(unusable)} 个短块已收到结果但内容无法使用，未重发；原始回应已保存在本机缓存。")
    if failed_indices:
        if len(failed_indices) < len(chunks):
            for index in failed_indices:
                chunk = chunks[index]
                results[index] = [failed_gap(chunk['start'], chunk['end'], index, len(chunks),
                                             endpoint.get('provider') or 'api',
                                             'response_unusable' if index in unusable else
                                             'submission_uncertain' if index in no_replay else 'request_failed')]
        missing_seconds = sum(float(chunks[i]["end"])-float(chunks[i]["start"]) for i in failed_indices)
        print(
            f"   [警告] {display}：{len(failed_indices)} 个短块最终失败"
            f"（约 {missing_seconds:.0f} 秒素材无字幕，可重跑识别补齐）"
        )
    for index, rows in enumerate(results):
        if rows and index not in progress.completed:progress.complete(index,rows,force=index==len(results)-1)
    progress.complete(max(progress.completed,default=0),[],force=True)
    references = [row for item in results if item for row in item]
    _save_api_evidence(endpoint["audit_root"], "merged", references)
    if not references:
        hint = "（检测到限流 HTTP 429：请稍后重试或降低并发）" if rate_limited else ""
        if no_replay and no_replay <= set(unusable):
            first = min(unusable)
            raise ResponseUnusable(unusable[first].reason, f"{display} 短块 {first + 1}/{len(chunks)}")
        if no_replay:
            raise SubmissionUncertain(f"{display} 服务端可能已受理短块，未自动重发，请先核对用量。")
        raise RuntimeError(
            f"{display} 没有成功返回任何短块。请检查 API Key、余额和网络。{hint}"
        )
    print(
        f"   [完成] {display}：{len(references)} 条文字（{len(chunks)} 个短块），"
        f"耗时 {time.perf_counter() - started:.1f} 秒。"
    )
    return references


def _filetrans_task_url(endpoint, task_id: str) -> str:
    """轮询 URL：与提交端点同根（自定义网关/新域名也能用）。"""
    base = str(endpoint.get("url") or "")
    marker = "/api/v1/"
    idx = base.find(marker)
    root = base[:idx] if idx >= 0 else "https://dashscope.aliyuncs.com"
    return f"{root}/api/v1/tasks/{task_id}"


def _filetrans_cancel_task(requests_module, endpoint, task_id: str) -> None:
    """用户取消后尽力取消云端任务（PENDING 可取消；失败不影响本地取消路径）。"""
    try:
        requests_module.post(
            _filetrans_task_url(endpoint, task_id) + "/cancel",
            headers={"Authorization": f"Bearer {endpoint['api_key']}"},
            timeout=(5, 15),
        )
    except Exception:
        pass


class _FiletransTaskError(RuntimeError):
    """filetrans 任务在服务端执行失败（携带服务端 code，如 InvalidParameter.ParseError）。"""

    def __init__(self, status: str, code: str, message: str):
        self.task_status = status
        self.code = code
        super().__init__(f"filetrans 任务失败（{status} / {code or 'no-code'}）：{message}")


def _filetrans_submit(requests_module, endpoint, file_url: str, context: str, parameters: dict) -> str:
    """提交异步转写任务，返回 task_id。

    四十一轮修正（用户实录 InvalidParameter.ParseError）：
    - `enable_words` 不是本路线合法参数（词级 words 结果自动返回）→ 删除；
    - `input.context` 是数组 [{role, content:[{type,text}]}]，不是 {user:[...]}；
    - 新域名（工作台 maas 域）要求 parameters 必传（空也要 {}）。
    提交 400 时先撤 context 再撤 parameters 之外的修饰。
    """
    headers = {
        "Authorization": f"Bearer {endpoint['api_key']}",
        "Content-Type": "application/json",
        # 官方要求：漏掉 X-DashScope-Async 会退化为同步调用而失败。
        "X-DashScope-Async": "enable",
    }
    input_block = {"file_urls": [file_url]}
    if str(context or "").strip():
        input_block["context"] = [
            {
                "role": "user",
                "content": [{"type": "input_text", "text": str(context)[:2000]}],
            }
        ]
    attempts = [
        {"model": endpoint["model"], "input": input_block, "parameters": dict(parameters)},
        {"model": endpoint["model"], "input": {"file_urls": [file_url]}, "parameters": dict(parameters)},
        {"model": endpoint["model"], "input": {"file_urls": [file_url]}, "parameters": {}},
    ]
    last_detail = ""
    for body in attempts:
        from .speaker_evidence import save_speaker_evidence, public_request
        save_speaker_evidence(endpoint.get("audit_root"),f"filetrans-submit-{time.time_ns()}",
            public_request(endpoint, parameters=body["parameters"], audio_files=len(body["input"]["file_urls"]),
                           has_context="context" in body["input"]))
        response = requests_module.post(endpoint["url"], headers=headers, json=body, timeout=(10, 60))
        try:
            payload = response.json() if callable(getattr(response, "json", None)) else {}
        except Exception:
            payload = {}
        if response.status_code == 200:
            task_id = str((payload.get("output") or {}).get("task_id") or "")
            if task_id:
                return task_id
            raise RuntimeError(
                "提交 filetrans 任务成功但没有 task_id："
                f"{payload.get('code', '')} {payload.get('message', '')}"
            )
        last_detail = (
            f"HTTP {response.status_code} / {payload.get('code', 'no-code')}："
            f"{payload.get('message', '') or response.reason}"
        )
    raise RuntimeError(f"提交 filetrans 任务失败（{last_detail}）")


def _filetrans_poll(
    requests_module,
    endpoint,
    task_id: str,
    *,
    poll_interval: float = 2.0,
    max_wait_seconds: float | None = None,
):
    """轮询到终态。SUCCEEDED 返回 transcription_url；FAILED/CANCELED 抛错。

    异步任务语义（用户规格）：submit 返回 ≠ 识别完成。每轮 poll 前检查取消，
    用户取消在 50ms~poll_interval 内退出。
    """
    deadline = time.monotonic() + (
        max_wait_seconds if max_wait_seconds is not None else 7200.0
    )
    reported = set()
    while True:
        _raise_if_queue_cancelled()
        response = requests_module.get(
            _filetrans_task_url(endpoint, task_id),
            headers={"Authorization": f"Bearer {endpoint['api_key']}"},
            timeout=(10, 60),
        )
        try:
            payload = response.json() if callable(getattr(response, "json", None)) else {}
        except Exception:
            payload = {}
        output = payload.get("output") or {}
        status = str(output.get("task_status") or "")
        if status and status not in reported:
            reported.add(status)
            print(f"   [OSS 文件转写] 任务状态：{status}")
        if status == "SUCCEEDED":
            # 只要任一子任务成功整体即 SUCCEEDED：必须找 subtask SUCCEEDED 的结果。
            for item in output.get("results") or []:
                if (
                    str(item.get("subtask_status") or "") == "SUCCEEDED"
                    and item.get("transcription_url")
                ):
                    return str(item["transcription_url"])
            details = "; ".join(
                f"{item.get('code')}:{item.get('message')}" for item in output.get("results") or []
            )
            raise _FiletransTaskError(status, "", f"任务完成但没有可用结果：{details or '无 results'}")
        if status in {"FAILED", "CANCELED", "EXPIRED", "CANCEL"}:
            message = str(output.get("message") or "")
            code = str(output.get("code") or "")
            if not message or not code:
                for item in output.get("results") or []:
                    if str(item.get("subtask_status") or "") != "SUCCEEDED":
                        code = code or str(item.get("code") or "")
                        message = message or str(item.get("message") or "")
            raise _FiletransTaskError(status, code, message or "未知原因")
        if time.monotonic() > deadline:
            raise TimeoutError(f"filetrans 任务超过安全时限（{task_id}）。")
        time.sleep(poll_interval)


def _filetrans_download(requests_module, transcription_url: str) -> dict:
    response = requests_module.get(transcription_url, timeout=(10, 180))
    if response.status_code != 200:
        raise RuntimeError(f"下载识别结果失败（HTTP {response.status_code}）。")
    return response.json()


def _filetrans_probability(row, fallback):
    value = row.get("confidence")
    if type(value) in (int, float) and 0 <= value <= 1:
        return float(value)
    return fallback


def _filetrans_task_rows(result_payload, audio_seconds: float) -> dict:
    """filetrans 结果（ms）→ verbose_json 同构 {text, segments, words}。

    复用 `_api_transcription_rows` 的展开/说话人继承/边界钳制：句 speaker_id
    进 segment.speaker，词缺 speaker 时按时间所处 segment 继承（三十八轮语义）。
    """
    def identifier(value, name):
        if type(value) not in (str, int) or not str(value).strip():
            raise ValueError(f"ASR Filetrans: invalid {name}")
        return value

    transcripts = list(result_payload.get("transcripts") or [])
    segments = []
    words = []
    for transcript in transcripts:
        channel = identifier(transcript.get("channel_id", 0), "channel_id")
        for sentence_index, sentence in enumerate(transcript.get("sentences") or []):
            begin_ms, end_ms = _transcript_interval(sentence, f"sentences[{sentence_index}]", "begin_time", "end_time")
            begin, end = begin_ms / 1000.0, end_ms / 1000.0
            if not isinstance(sentence.get("text"), str) or not sentence["text"].strip():
                raise ValueError(f"ASR sentences[{sentence_index}]: invalid or missing text")
            reported = _filetrans_probability(sentence, None)
            segment = {
                "start": begin,
                "end": end,
                "text": str(sentence.get("text") or ""),
                "confidence": reported if reported is not None else 0.78,
                "confidence_available": reported is not None,
                "confidence_source": ("provider_reported" if reported is not None
                                      else "not_reported"),
                "sentence_id": identifier(sentence.get("sentence_id", sentence_index), "sentence_id"),
                "channel_id": channel,
            }
            if sentence.get("unmeasured"):
                segment["timestamp_source"] = "request_bounds_coarse"
            speaker = sentence.get("speaker_id")
            if speaker is not None:
                segment["speaker"] = identifier(speaker, "speaker_id")
            segments.append(segment)
            for index, word in enumerate(sentence.get("words") or []):
                a, b = _transcript_interval(word, f"sentences[{sentence_index}].words[{index}]", "begin_time", "end_time")
                token = word.get("text", word.get("word"))
                punctuation = word.get("punctuation", "")
                if not isinstance(token, str) or not isinstance(punctuation, str) or not (token + punctuation).strip():
                    raise ValueError(f"ASR Filetrans words[{index}]: invalid text or punctuation")
                entry = {
                    "start": a / 1000.0,
                    "end": b / 1000.0,
                    "text": token + punctuation,
                    "confidence": _filetrans_probability(word, segment["confidence"]),
                    "confidence_available": _filetrans_probability(word, None) is not None,
                }
                entry["sentence_id"] = segment["sentence_id"]
                entry["channel_id"] = segment["channel_id"]
                word_speaker=word.get('speaker_id',speaker)
                if word_speaker is not None:
                    entry["speaker"] = identifier(word_speaker, "speaker_id")
                words.append(entry)
    text = str((transcripts[0] if transcripts else {}).get("text") or "")
    return {"text": text, "segments": segments, "words": words}


def _transcribe_qwen_filetrans(
    audio_path,
    audio,
    *,
    endpoint=None,
    requests_module=None,
    storage=None,
):
    """Qwen 录音文件识别（异步 filetrans）整段转写，返回 reference 行。

    生命周期：PREPARING_AUDIO → UPLOADING → SUBMITTING → (PENDING/RUNNING) →
    DOWNLOADING_RESULT → PARSING → CLEANING_UP → COMPLETED/FAILED。
    上传进度与识别进度分开汇报；try/finally 保证成功/失败/取消都删临时对象。
    OSS AccessKey 只用于签名，绝不进入 Qwen 请求体或日志。
    """
    import requests as requests_package

    from twobyteasr.providers.llm_config import asr_api_display, qwen_asr_endpoint_from_settings
    from twobyteasr.providers.temp_audio_storage import oss_storage_from_settings, redact_signed_url

    runtime_settings = _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
    endpoint = dict(endpoint or qwen_asr_endpoint_from_settings(runtime_settings))
    requests_module = requests_module or requests_package
    display = asr_api_display(endpoint)
    models = runtime_settings.get("models", {}) or {}
    auto_delete = bool(models.get("oss_auto_delete", True))
    if storage is None:
        storage = oss_storage_from_settings(runtime_settings)
        if storage is None:
            raise RuntimeError(
                "未配置 OSS 临时存储：Qwen 录音文件识别需要先把音频上传到你的"
                "阿里云 OSS（设置 → 云端 ASR 中转存储，AccessKey 用 DPAPI 加密保存）。"
            )
    audio_seconds = float(len(audio) or 0) / float(AUDIO_SAMPLE_RATE)
    from .speaker_evidence import save_speaker_evidence, scope_request_speakers
    endpoint.setdefault("audit_root",str(Path(media_cache_context(audio_path)["cache_dir"])/"speaker-evidence"))
    context = build_qwen_asr_context(audio_path)
    started = time.perf_counter()
    stored = None
    task_id = None
    print(
        f"   [OSS 文件转写] PREPARING_AUDIO：整段音频 {audio_seconds / 60:.1f} 分钟"
        f"（{display}，服务端 VAD，不做本地切块）"
    )
    wav_data = _pcm16_wav_bytes(audio)
    try:
        _raise_if_queue_cancelled()
        print(
            f"   [OSS 文件转写] UPLOADING：{len(wav_data) / 1048576:.1f} MB → {storage.describe()}"
        )
        stored = storage.upload_audio(wav_data, "wav")
        url = storage.create_download_url(stored.key)
        # 日志红线：预签名 URL 的 query 含签名凭据派生值，必须脱敏。
        print(f"   [OSS 文件转写] 预签名 URL（TTL 内有效）：{redact_signed_url(url)}")
        storage.verify_download_url(url)
        print("   [OSS 文件转写] SUBMITTING：提交异步识别任务…")
        # 任务级参数降级链：提交接口只做惰性校验（400 拦不住执行期
        # InvalidParameter.ParseError——用户实录四十一轮），所以任务在服务端
        # 因参数被拒时换更保守的参数重提。词级 words 结果自动返回无需参数；
        # diarization_enabled 给说话人分离；新域名要求 parameters 必传。
        variants = (
            ("context+diarization", {"diarization_enabled": True}, True),
            ("diarization", {"diarization_enabled": True}, False),
        )
        for label, parameters, use_context in variants:
            task_id = _filetrans_submit(
                requests_module,
                endpoint,
                url,
                context if use_context else "",
                parameters,
            )
            print(
                f"   [OSS 文件转写] 任务已受理（task_id={task_id}，参数={label}），"
                "进入 PENDING/RUNNING 轮询…"
            )
            try:
                result_url = _filetrans_poll(requests_module, endpoint, task_id)
                print("   [OSS 文件转写] DOWNLOADING_RESULT：下载识别结果…")
                result_payload = _filetrans_download(requests_module, result_url)
                save_speaker_evidence(endpoint["audit_root"],"filetrans-original",result_payload)
                print("   [OSS 文件转写] PARSING：解析句/词级时间戳（ms→s）…")
                rows = _api_transcription_rows(
                    _filetrans_task_rows(result_payload, audio_seconds),
                    {"start": 0.0, "end": audio_seconds},
                )
                save_speaker_evidence(endpoint["audit_root"],"filetrans-normalized",rows)
                rows = scope_request_speakers(rows,0,1)
                break
            except _FiletransTaskError as exc:
                retryable = (
                    "InvalidParameter" in f"{exc.code} {exc}"
                    and (label, parameters, use_context) != variants[-1]
                )
                if not retryable:
                    raise
                print(
                    f"   [OSS 文件转写][警告] 服务端拒绝参数（{exc.code or exc.task_status}），"
                    f"降级为更保守参数重提（{label} → 下一级）…"
                )
                continue
    except CancelledError:
        if task_id:
            _filetrans_cancel_task(requests_module, endpoint, task_id)
        raise
    finally:
        if stored is not None:
            if auto_delete:
                print(f"   [OSS 文件转写] CLEANING_UP：删除临时对象 {stored.key}")
                storage.delete_object(stored.key)
            else:
                print(
                    f"   [OSS 文件转写] 已按设置保留临时对象 {stored.key}"
                    "（自动删除关闭；48 小时后由启动清理兜底）"
                )
    if not rows:
        raise RuntimeError(f"{display} 识别完成但没有可用的字幕行（可能整段无人声）。")
    speakers = {row.get("speaker") for row in rows if row.get("speaker")}
    print(
        f"   [完成] {display}：{len(rows)} 行字幕、{len(speakers)} 位说话人，"
        f"耗时 {time.perf_counter() - started:.1f} 秒。"
    )
    return rows


@wanted('firered_llm')
def _run_firered_llm_worker(chunks, *, keep_empty=False):
    """Transcribe bounded ASR chunks in the isolated FireRed LLM environment."""
    import subtitle_core

    root = os.path.abspath(subtitle_core.SCRIPT_DIR)
    from twobyteasr.system.runtime_registry import resolve_runtime_python

    python_executable = resolve_runtime_python("firered_llm")
    worker = os.path.join(root, "firered_llm_worker.py")
    from twobyteasr.runtime_paths import resolve_model_dir

    model_dir = str(resolve_model_dir("FireRedASR2-LLM"))
    for path, label in (
        (python_executable, "FireRed LLM 独立 Python"),
        (worker, "FireRed LLM worker"),
        (model_dir, "FireRedASR2-LLM 模型"),
    ):
        if not os.path.exists(path):
            raise RuntimeError(f"缺少 {label}：{path}")

    with tempfile.TemporaryDirectory(prefix="firered_llm_asr_") as temp_dir:
        jobs = []
        for index, chunk in enumerate(chunks, 1):
            wav_path = os.path.join(temp_dir, f"chunk_{index:04d}.wav")
            write_pcm16_wav(wav_path, chunk["audio"][0])
            jobs.append({"segment_id": index, "path": wav_path})
        manifest_path = os.path.join(temp_dir, "manifest.json")
        output_path = os.path.join(temp_dir, "results.json")
        Path(manifest_path).write_text(
            json.dumps({"jobs": jobs, "keep_empty": keep_empty}, ensure_ascii=False), encoding="utf-8"
        )

        environment = os.environ.copy()
        environment["PYTHONUTF8"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"
        process = popen_hidden_subprocess(
            [
                python_executable,
                worker,
                "--manifest",
                manifest_path,
                "--output",
                output_path,
                "--model-dir",
                model_dir,
            ],
            purpose="FireRed LLM worker",
            process_factory=subprocess.Popen,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
        )
        from .cache import record_run_event
        record_run_event('asr_worker_started', model_id='firered_llm', backend='firered_llm',
                         role='asr_worker', pid=process.pid, input_windows=len(jobs),
                         result_type='independent_transcription')
        output_lines = []

        def read_output():
            for line in process.stdout or ():
                value = line.rstrip()
                output_lines.append(value)
                if value.startswith("[2BYTEASR_FIRERED_LLM]"):
                    print(f"      {value}", flush=True)

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        deadline = time.monotonic() + max(1800.0, len(jobs) * 180.0)
        try:
            while process.poll() is None:
                _raise_if_queue_cancelled()
                if time.monotonic() > deadline:
                    raise TimeoutError("FireRedASR2-LLM 子进程超过安全时限。")
                time.sleep(0.2)
            reader.join(timeout=5)
        except BaseException:
            stop_process_tree(process)
            raise
        record_run_event('asr_worker_exited', model_id='firered_llm', backend='firered_llm',
                         role='asr_worker', pid=process.pid, returncode=process.returncode)
        if process.returncode != 0:
            raise RuntimeError(
                "FireRedASR2-LLM 子进程失败：" + "\n".join(output_lines[-20:])
            )
        with open(output_path, "r", encoding="utf-8") as stream:
            rows = worker_windows(json.load(stream).get("results"), jobs, "firered_llm", require_ids=True)
            values = {item["segment_id"]: item.get("text") for item in rows}
        references = []
        for index, chunk in enumerate(chunks, 1):
            if index not in values:
                raise RuntimeError(f"FireRedASR2-LLM 缺少音频窗口 {index} 的处理结果。")
            raw_text = values[index]
            text = _worker_text(raw_text, 'firered_llm')
            if keep_empty or content_only(text):
                references.append({"start": chunk["start"], "end": chunk["end"], "text": text,
                                   "raw_text": raw_text, "source_window_id": index})
        if not references:
            raise RuntimeError("FireRedASR2-LLM 没有生成可用文字。")
        return references


def transcribe_firered_llm_reference(audio_path, speech_regions, shared_audio=None, *, keep_empty=False):
    audio = shared_audio if shared_audio is not None else decode_audio_to_array(audio_path)
    chunks = build_qwen_asr_chunks(audio, speech_regions, AUDIO_SAMPLE_RATE)
    if not chunks:
        return []
    print(f"   加载 FireRedASR2-LLM，转写 {len(chunks)} 个人声短块...")
    references = _run_firered_llm_worker(chunks, keep_empty=True) if keep_empty else _run_firered_llm_worker(chunks)
    print(f"   [完成] FireRedASR2-LLM：{len(references)}/{len(chunks)} 个短块。")
    return references


def _recognized_confidence(result, default=0.0):
    """Read a recognizer-provided confidence without substituting consensus."""
    candidates = []
    if isinstance(result, dict):
        candidates.extend(result.get(key) for key in ("confidence", "probability", "score"))
    else:
        candidates.extend(getattr(result, key, None) for key in ("confidence", "probability", "score"))
    for value in candidates:
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            continue
        if 0.0 <= numeric <= 1.0:
            return numeric
    return float(default)


def api_uploads_whole_file(endpoint) -> bool:
    """The cloud model gets the whole waveform and finds speech itself.

    Local VAD regions are never read for these models, so the pipeline runs
    VAD beside the upload instead of before it (2026-10-22: 26 s of a
    491 s MOSS Pro task were VAD waiting in front of the upload).
    """
    from ..providers.cloud_asr_jobs import SPARK
    from ..providers.qwen31_asr import FLASH_MODELS, is_filetrans_model
    from ..providers.mosi_asr import MODEL as MOSI_MODEL
    from ..providers.mai_transcribe import PROTOCOLS
    endpoint = endpoint or {}
    model = endpoint.get('model')
    from ..providers.recording_catalog import SERVICES
    return (endpoint.get('protocol') in SERVICES or endpoint.get('protocol') in PROTOCOLS
            or model in FLASH_MODELS | {SPARK, MOSI_MODEL} or is_filetrans_model(model))


def transcribe_qwen_reference(
    audio_path,
    speech_regions,
    shared_audio=None,
    *,
    backend_override=None,
):
    """Qwen3-ASR 1.7B 提供第三份中文文字证据，不生成或修改时间戳。"""
    from twobyteasr.recognition.cache import record_run_event

    use_qwen = bool(_legacy_runtime_value("USE_QWEN_ASR_REFERENCE", USE_QWEN_ASR_REFERENCE))
    backend = str(
        backend_override
        if backend_override is not None
        else _legacy_runtime_value("QWEN_ASR_BACKEND", QWEN_ASR_BACKEND)
    )
    if backend_override is not None:
        use_qwen = True
    if not use_qwen or backend == "off":
        return []
    if backend == 'haas_ja':
        from .haas_backend import transcribe
        from ..subtitle_rules.language_rules import normalize_language
        task = get_runtime_context()
        if normalize_language(task.requested_language) != 'ja':
            record_run_event('haas_review_skipped', reason='japanese_scope_unconfirmed')
            return []
        try:
            audio = shared_audio if shared_audio is not None else decode_audio_to_array(audio_path)
            return transcribe(audio, speech_regions, task)
        except CancelledError:
            raise
        except Exception as exc:
            record_run_event('haas_review_failed', error_type=type(exc).__name__)
            add_review_item(0.0, 'Haas 複核失敗', str(exc)[:160], priority=2)
            return []
    if backend in {'cohere_transcribe', 'cohere_transcribe_nano'}:
        from . import cohere_backend
        from ..subtitle_rules.language_rules import normalize_language
        task = get_runtime_context()
        if normalize_language(task.requested_language) != 'ja':
            record_run_event('cohere_review_skipped', backend=backend, reason='japanese_scope_unconfirmed')
            return []
        try:
            audio = shared_audio if shared_audio is not None else decode_audio_to_array(audio_path)
            return [row for row in cohere_backend.transcribe(backend, audio, speech_regions, task)
                    if not row.get("cloud_gap")]
        except CancelledError:
            raise
        except Exception as exc:
            if backend_override is not None:
                raise
            record_run_event('cohere_review_failed', backend=backend, error_type=type(exc).__name__)
            add_review_item(0.0, 'Cohere 复核失败', str(exc)[:160], priority=2)
            return []
    if backend == "whisper_turbo":
        try:
            return transcribe_whisper_reference(audio_path, speech_regions, shared_audio)
        except CancelledError:
            raise
        except Exception as exc:
            if backend_override is not None:
                raise
            print(f"   [警告] Whisper 复核失败，自动沿用 FireRed/MOSS：{exc}")
            add_review_item(0.0, "Whisper失败", str(exc)[:160], priority=2)
            return []
    if backend in {"sensevoice", "funasr_nano"}:
        try:
            return transcribe_funasr_reference(
                backend, audio_path, speech_regions, shared_audio
            )
        except CancelledError:
            raise
        except Exception as exc:
            if backend_override is not None:
                # 主力路径（backend_override）失败必须如实上报：吞成空结果
                # 会让整轮识别以 empty_result 失败且日志找不到原因
                # （三十一轮 SenseVoice 用户实录）。
                raise
            print(f"   [警告] {backend} 复核失败，自动沿用 FireRed/MOSS：{exc}")
            add_review_item(0.0, f"{backend}失败", str(exc)[:160], priority=2)
            return []

    if backend == "firered_llm":
        try:
            return transcribe_firered_llm_reference(
                audio_path, speech_regions, shared_audio
            )
        except CancelledError:
            raise
        except Exception as exc:
            print(f"   [警告] FireRedASR2-LLM 复核失败：{exc}")
            add_review_item(0.0, "FireRed LLM失败", str(exc)[:160], priority=2)
            return []

    model = None
    audio = shared_audio
    owns_audio = shared_audio is None
    try:
        sampling_rate = AUDIO_SAMPLE_RATE
        if audio is None:
            audio = decode_audio_to_array(audio_path)
        # 三十六轮：API 主力（backend_override 来自 transcribe_primary_reference）
        # 用 10s 短块——MAI segment 粒度粗 + 25s 块让多句共享一个时间戳，
        # 匀速兜底误差到秒级（异环自行车实录）。API 复核保持 25s（只要文字）。
        # gap>1s 的相邻 VAD 区间不合并：合并会把中间静音摊进字幕时间。
        # 四十轮：filetrans 协议例外——整段上传 OSS 交给服务端 VAD，本地不切块。
        api_primary = backend == "api" and backend_override is not None
        if backend == "api":
            from twobyteasr.providers.llm_config import qwen_asr_endpoint_from_settings

            api_endpoint = dict(get_runtime_context().asr_endpoint_snapshot or
                qwen_asr_endpoint_from_settings(
                    _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
                )
            )
            from ..providers.llm_config import validate_qwen_asr_endpoint
            validate_qwen_asr_endpoint(api_endpoint)
            from ..providers.mai_transcribe import PROTOCOLS, request_ranges
            if api_endpoint.get("protocol") in PROTOCOLS:
                chunks = [{"start": lo / sampling_rate, "end": hi / sampling_rate,
                           "audio": (audio[lo:hi], sampling_rate)}
                          for lo, hi in request_ranges(audio, api_endpoint) if hi > lo]
                return _transcribe_api_owned(audio_path, chunks, publish_primary=api_primary)
            if api_uploads_whole_file(api_endpoint):
                # Native workers receive the complete frozen analysis waveform;
                # their own bounded chunks retain silence and exact offsets.
                return _transcribe_api_owned(audio_path,[dict(start=0,end=len(audio)/sampling_rate,
                    audio=(audio,sampling_rate))],publish_primary=api_primary)
        chunks = build_qwen_asr_chunks(
            audio,
            speech_regions,
            sampling_rate,
            chunk_seconds=(
                QWEN_ASR_API_CHUNK_SECONDS if api_primary else None
            ),
            max_merge_gap_seconds=(1.0 if api_primary else None),
            local_pause_split=backend == "local", focus_speech=backend == "local",
        )
        record_run_event("asr_review_scope", backend=backend,
            reason="vad_speech_windows; not confidence_placeholder_trigger",
            scope_kind="whole_speech_short_windows", chunk_count=len(chunks),
            ranges=[{"start":item["start"], "end":item["end"]} for item in chunks],
            audio_seconds=len(audio)/sampling_rate,
            reviewed_window_seconds=sum(item["end"]-item["start"] for item in chunks))
        if not chunks:
            label = "Qwen3-ASR"
            if backend == "api":
                from twobyteasr.providers.llm_config import asr_api_display, qwen_asr_endpoint_from_settings

                label = asr_api_display(
                    qwen_asr_endpoint_from_settings(
                        _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
                    )
                )
            print(f"   [警告] {label} 没有可转写的人声短块，本次跳过。")
            return []

        if backend == "api":
            return _transcribe_api_owned(audio_path, chunks, publish_primary=api_primary)
        if backend != "local":
            return []

        # A frozen GUI and a source process must send the same PCM, context and
        # generation policy to the same managed worker. Historical in-process
        # batches and PCM16 worker WAVs were different recognition inputs.
        model_path = resolve_qwen_asr_local_source()
        if not model_path:
            raise RuntimeError("Qwen3-ASR local model directory is missing")
        context = build_qwen_asr_context(audio_path)
        from ..glossary.adaptive_delivery import local_context
        base_context = context
        # The independent review pass must never echo a personalized hint
        # back as corroboration of the very same rule.
        if backend_override == "local":
            context = local_context(get_runtime_context(), base_context, min(192, QWEN_CONTEXT_MAX_CHARS))
        evidence_root = str(Path(media_cache_context(audio_path)["cache_dir"]) / "speaker-evidence")
        return _transcribe_qwen_worker(audio, chunks, model_path,
            context=context, evidence_root=evidence_root,
            **({"private_context": True} if context != base_context else {}))
    except CancelledError:
        raise
    except Exception as exc:
        if backend_override is not None:
            # 主力路径失败必须如实上报（三十一轮 SenseVoice 教训），
            # 吞成空结果会让整轮识别以 misleading 的 empty_result 失败。
            raise
        label = "Qwen3-ASR"
        category = "Qwen3失败"
        if backend == "api":
            try:
                from twobyteasr.providers.llm_config import (
                    asr_api_display,
                    qwen_asr_endpoint_from_settings,
                )

                label = asr_api_display(
                    qwen_asr_endpoint_from_settings(
                        _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
                    )
                )
            except Exception:
                label = "ASR API"
            category = "API复核失败"
        print(f"   [警告] {label} 复核失败：{exc}")
        add_review_item(
            0.0,
            category,
            str(exc)[:160],
            priority=2,
        )
        if backend == "local":
            raise RuntimeError(f"Qwen3-ASR inference failed: {type(exc).__name__}: {exc}") from exc
        return []
    finally:
        session_owned = model is not None and _qwen_model_is_session_owned(model)
        if model is not None and not session_owned:
            del model
        if owns_audio and audio is not None:
            del audio
        import gc

        gc.collect()
        if backend == "local" and model is not None and not getattr(sys, "frozen", False):
            # frozen GUI has no in-process torch; the worker subprocess owns
            # its GPU memory and releases it on exit. Importing torch here
            # would raise in the finally block and discard the worker result.
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()


def write_pcm16_wav(path, audio):
    """从统一 float32 采样直接写 WAV，避免 ffmpeg 分段 seek 的时间取整。"""
    import numpy as np

    samples = np.asarray(audio)
    with wave.open(str(path), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(AUDIO_SAMPLE_RATE)
        for start in range(0, len(samples), AUDIO_SAMPLE_RATE*30):
            _raise_if_queue_cancelled()
            pcm = np.clip(samples[start:start+AUDIO_SAMPLE_RATE*30], -1.0, 1.0)
            pcm = np.rint(pcm*32767.0).astype('<i2', copy=False)
            wav_file.writeframes(pcm.tobytes())



_TLS_MARKERS = ('HTTPS 证书校验失败', 'CERTIFICATE_VERIFY_FAILED', 'certificate verify failed',
                'unable to get local issuer certificate', 'self signed certificate in certificate chain')


def network_certificate_problem(stderr):
    """An explained network-certificate problem for a cloud worker's stderr, or None."""
    text = str(stderr or '')
    if not any(marker.lower() in text.lower() for marker in _TLS_MARKERS):
        return None
    import re as _re
    found = _re.search(r'诊断 ([0-9a-f]{32})', text)
    return dict(category='tls_certificate', retryable=True, remote_task_kept=True,
                diagnostic_id=found.group(1) if found else '',
                message='云端识别的 HTTPS 证书校验失败（网络证书问题，不是本机模型损坏）。',
                action=('已受理的云端任务编号已保存，网络恢复后重试会继续查询原任务，不会重复上传或计费。'
                        '若持续出现，请检查代理、杀毒软件的 HTTPS 扫描或系统时间，并在设置的网络诊断中查看'
                        + (f'诊断 {found.group(1)}。' if found else '最近一次诊断。')))


def _reported_worker_device(stdout):
    """Device actually reported by a worker; never infer CUDA from success."""
    device='unknown'
    prefixes=('[2BYTEASR_FUNASR] ', '[2BYTEASR_FIRERED_AED] ', '[2BYTEASR_QWEN] ',
              '[2BYTEASR_QWEN3_ALIGNER] ','[2BYTEASR_MFA_ALIGNER] ','[2BYTEASR_JA_CTC_ALIGNER] ',
              '[2BYTEASR_COHERE] ','[2BYTEASR_COHERE_ALIGNER] ')
    for line in stdout.splitlines():
        if not line.startswith(prefixes):
            continue
        try:event=json.loads(line.partition(' ')[2])
        except (ValueError,TypeError):continue
        if not isinstance(event,dict):continue
        value=event.get('device') or (event.get('kind') if event.get('event')=='device' else None)
        if isinstance(value,str) and (value=='cpu' or value.split(':')[0] in ('cuda','mps')):
            device=value
    return device


# Longest wait for the task id of a finished upload after 安全取消; the queue
# supervisor ends the whole run 15 s after the click.
CANCEL_RECEIPT_SECONDS = 11


@for_models
def _run_isolated_asr_worker(command, output_path, *, model_id, audio_input, model_path, entrypoint,
                             input_text=None, event_handler=None, cancel_handler=None, timeout_seconds=None, tail_check=False):
    """Run a model worker and return parsed JSON plus process telemetry."""
    if model_id in {'diarizen', 'vibevoice_1_5b', 'vibevoice_7b'}:
        raise RuntimeError('此模型已从当前程序移除；请使用模型工坊中的现有模型。')
    from twobyteasr.system.processes import popen_hidden_subprocess, stop_process_tree

    started_wall = time.time()
    started_perf = time.perf_counter()
    from twobyteasr.system.processes import external_python_environment
    from twobyteasr.python_runtime_identity import file_identity, environment_difference, save_identity
    environment = external_python_environment()
    # Workers import application modules from the installed bundle. Keep
    # generated bytecode out of that tree, including in Python's isolated mode.
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    command = list(command)
    if command[1:2] == ["-I"] and command[2:3] != ["-B"]:
        command.insert(2, "-B")
    if entrypoint == "sensevoice_worker.py":
        from twobyteasr.system.runtime_registry import load_registry
        save_identity("production-launch", dict(command=list(map(str, command)), cwd=os.getcwd(),
            selected=file_identity(command[0]), registration=load_registry().get("main"),
            environment_difference=environment_difference(os.environ, environment)))
    process = popen_hidden_subprocess(
        command, purpose=f"{model_id} ASR worker", process_factory=subprocess.Popen,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        encoding="utf-8", errors="replace", env=environment,
        stdin=subprocess.PIPE if input_text is not None else None,
        # A finished transcript never waits long for an optional check.
        **({"device_patience": 20.} if tail_check else {}),
    )
    # Drain both pipes continuously, publish completed work, and own cancellation.
    import queue
    from collections import deque
    from .cache import record_run_event
    lines=queue.Queue(maxsize=256)
    from .model_execution import canonical_model_id
    worker_identity = dict(model_id=canonical_model_id(model_id), backend=model_id.lower(), pid=process.pid,
                           worker=str(entrypoint), runtime=str(command[0]),
                           role='voice_activity' if model_id=='firered_vad' else 'speaker_diarization' if model_id=='diarizen' else 'primary_transcription' if model_id in {'PRIMARY_API','vibevoice_1_5b','vibevoice_7b'} else 'asr_worker',
                           execution='worker_process_started', loaded=None)
    record_run_event('asr_worker_started', **worker_identity)
    record_run_event('MODEL_STARTED', **worker_identity)
    stop_readers=threading.Event()
    captured={'stdout':deque(maxlen=200),'stderr':deque(maxlen=200)}
    def read_pipe(pipe,kind):
        try:
            for line in iter(pipe.readline,''):
                while not stop_readers.is_set():
                    try:lines.put((kind,line),timeout=.1);break
                    except queue.Full:pass
                if stop_readers.is_set():break
        finally:pipe.close()
    readers=[threading.Thread(target=read_pipe,args=(pipe,kind),daemon=True)
             for pipe,kind in ((process.stdout,'stdout'),(process.stderr,'stderr'))]
    for reader in readers:reader.start()
    from ..providers.cloud_api_worker import OwedReceipts, remote_cancel_receipt
    owed = OwedReceipts()
    deadline=(time.perf_counter() if tail_check else started_perf)+max(60.,float(os.environ.get('TWOBYTEASR_ASR_WORKER_TIMEOUT',str(timeout_seconds or 3600))))
    last_output=last_heartbeat=time.perf_counter()
    try:
        if input_text is not None:
            process.stdin.write(input_text)
            process.stdin.close()
        while process.poll() is None or any(t.is_alive() for t in readers) or not lines.empty():
            _raise_if_queue_cancelled()
            if time.perf_counter()>deadline:raise RuntimeError(f'{model_id} worker timeout')
            try:kind,line=lines.get(timeout=.1)
            except queue.Empty:
                now=time.perf_counter()
                if 'ALIGNER' in str(model_id).upper() and now-last_heartbeat>=5:
                    last_heartbeat=now
                    record_run_event('alignment_progress',engine=model_id,worker_pid=process.pid,
                        label={'MFA-ALIGNER':'MFA 切点复核','QWEN3-ALIGNER':'Qwen3 字级对齐',
                               'JA-CTC-ALIGNER':'日语 CTC 句首复核',
                               'COHERE-ALIGNER':'Cohere 字词对齐'}.get(model_id,str(model_id)),
                        worker_state='running',heartbeat=True,process_alive=process.poll() is None,
                        last_output_seconds=round(now-last_output,1))
                continue
            last_output=time.perf_counter()
            if event_handler is not None and line.startswith('[2BYTEASR_API] '):
                # Already in the run record; kept out of the failure text, where
                # whole result batches buried the real error (2026-10-23).
                event = json.loads(line[len('[2BYTEASR_API] '):])
                owed.note(event)
                event_handler(event)
                continue
            captured[kind].append(line)
            for marker, engine_label in (('[2BYTEASR_QWEN3_ALIGNER] ', 'Qwen3 字级对齐'),
                                         ('[2BYTEASR_MFA_ALIGNER] ', 'MFA 切点复核'),
                                         ('[2BYTEASR_JA_CTC_ALIGNER] ', '日语 CTC 句首复核'),
                                         ('[2BYTEASR_COHERE_ALIGNER] ', 'Cohere 字词对齐')):
                if line.startswith(marker):
                    detail = json.loads(line[len(marker):])
                    record_run_event('alignment_progress', engine=model_id, label=engine_label,
                        worker_pid=process.pid, worker_state=detail.get('event'),
                        **{key: value for key, value in detail.items() if key != 'event'})
                    break
            if line.startswith('[2BYTEASR_QWEN3_ASR] '):
                event = json.loads(line[len('[2BYTEASR_QWEN3_ASR] '):])
                record_run_event('asr_worker_progress', backend='qwen_local', worker_pid=process.pid,
                                 worker_state=event.get('event'),
                                 **{k: v for k, v in event.items() if k != 'event'})
                if event_handler is not None:
                    event_handler(event)
            if event_handler is not None and line.startswith('[2BYTEASR_COHERE] '):
                event_handler(json.loads(line[len('[2BYTEASR_COHERE] '):]))
            if line.startswith('[2BYTEASR_SPEAKER] '):
                event=json.loads(line[len('[2BYTEASR_SPEAKER] '):])
                record_run_event('speaker_progress',worker_pid=process.pid,**event)
                if model_id in {'diarizen','vibevoice_1_5b','vibevoice_7b'} and event.get('phase')=='loaded':
                    record_run_event('MODEL_LOADED',model_id=model_id,backend=model_id,loaded=True,pid=process.pid,role=worker_identity['role'])
                if event_handler is not None:event_handler(event)
                continue
            if line.startswith('[2BYTEASR_FIRERED_VAD] '):
                detail = json.loads(line[len('[2BYTEASR_FIRERED_VAD] '):])
                record_run_event('vad_worker_progress', model_id='firered_vad', worker_pid=process.pid,
                    worker_state=detail.pop('event', 'progress'), **detail)
            marker='[2BYTEASR_FIRERED_AED] '
            if line.startswith(marker):
                try:event=json.loads(line[len(marker):])
                except (ValueError,TypeError):continue
                if event.get('event')=='batch_completed':
                    from .run_context import get_runtime_context
                    if tail_check:
                        # Evidence from an isolated slice has a local time origin.
                        # It must never populate the full recording's timeline.
                        continue
                    graph=get_runtime_context().long_pipeline
                    if graph is not None:graph.add_timeline_rows(event.get('rows') or [])
                    record_run_event('asr_evidence_delta',backend='firered',state='provisional_evidence',
                        worker_pid=process.pid,**{key:value for key,value in event.items() if key!='event'})
                elif event.get('event')=='checkpoint_saved':
                    record_run_event('cache_write',stage='firered_window',path=event['path'])
                elif event.get('event') in {'loading','loaded','model_dtype','concurrency_reduced','batch_budget','checkpoints_reused','batch_started','batch_heartbeat','recheck_started'}:
                    record_run_event('asr_worker_progress',backend='firered',worker_pid=process.pid,
                        worker_state=event['event'],**{key:value for key,value in event.items() if key!='event'})
        _raise_if_queue_cancelled()
    except BaseException:
        if cancel_handler is not None:
            if process.poll() is None:
                try:
                    cancel_handler()
                except OSError:
                    pass  # The process tree is still retired below.
            # Drain the worker's cancellation receipt while it exits. Ignore
            # late transcription results so no cancelled work is published.
            # An upload the provider has completely received is owed a task id:
            # killing the worker before it arrives loses the only way to pick
            # the paid task up again (2026-12-21). The run's own limit is 15 s.
            cancelled = time.perf_counter()
            while (time.perf_counter() < cancelled + (CANCEL_RECEIPT_SECONDS if owed else 4)
                   and (process.poll() is None or any(reader.is_alive() for reader in readers)
                        or not lines.empty())):
                try:
                    _, line = lines.get(timeout=.05)
                    if event_handler is not None and line.startswith('[2BYTEASR_API] '):
                        event = json.loads(line[len('[2BYTEASR_API] '):])
                        owed.note(event)
                        if remote_cancel_receipt(event):
                            event_handler(event)
                except (queue.Empty, ValueError, OSError):
                    pass
        # Windows venv launchers are parents of the actual Python worker.
        # taskkill completion may precede descendant handle release.
        import psutil
        try:children=psutil.Process(process.pid).children(recursive=True)
        except psutil.Error:children=[]
        stop_process_tree(process)
        _,pending_children=psutil.wait_procs(children,timeout=3)
        for child in pending_children:
            try:child.kill()
            except psutil.NoSuchProcess:pass
        if pending_children:psutil.wait_procs(pending_children,timeout=3)
        raise
    finally:
        stop_readers.set()
        for reader in readers:reader.join(timeout=5)
        record_run_event('asr_worker_exited',model_id=canonical_model_id(model_id),backend=model_id.lower(),pid=process.pid,
            returncode=process.poll(),readers_stopped=not any(t.is_alive() for t in readers))
    stdout,stderr=''.join(captured['stdout']),''.join(captured['stderr'])
    worker_device=_reported_worker_device(stdout)
    worker_cuda=None if worker_device=='unknown' else worker_device.startswith('cuda')
    elapsed_ms = (time.perf_counter() - started_perf) * 1000.0
    if process.returncode != 0:
        log = f"{model_id} worker failed (exit {process.returncode}):\nstdout:\n{stdout[-4500:]}\nstderr:\n{stderr[-1500:]}"
        from twobyteasr.providers.cloud_api_worker import failure_from_text
        problem = failure_from_text(stderr) if model_id == 'PRIMARY_API' else None
        if problem:
            # The explained cause goes first; truncated displays keep it.
            error = RuntimeError(str(problem.get('message') or '') + (' ' + str(problem['action']) if problem.get('action') else '')
                                 + '\n\n' + log)
            error.problem = problem
            raise error
        tls_problem = network_certificate_problem(stderr) if model_id == 'PRIMARY_API' else None
        if tls_problem:
            # 2026-11-25 (真拳伝説 03): a certificate failure while polling MOSS was
            # shown as a broken model runtime. It is a network trust problem; the
            # accepted remote task is saved and resumed on the next run.
            error = RuntimeError(tls_problem['message'] + ' ' + tls_problem['action'] + '\n\n' + log)
            error.problem = tls_problem
            raise error
        # 2026-12-08: a refused online request is not a broken local runtime.
        error = RuntimeError(
            ('在线识别没有完成：服务商拒绝了请求或连接出错，原因见下方。\n' if model_id == 'PRIMARY_API' else
             f'模型运行时（{command[0]}）启动或执行失败。请在模型工坊校验与修复该模型运行环境。\n') + log)
        if model_id == 'firered_vad':
            progress = {}
            for line in stdout.splitlines():
                if line.startswith('[2BYTEASR_FIRERED_VAD] '):
                    progress = json.loads(line[len('[2BYTEASR_FIRERED_VAD] '):])
            error.vad_execution = dict(progress, status='partial_failed' if progress.get('processed_seconds',0) else 'failed')
            record_run_event('MODEL_FAILED', model_id='firered_vad', backend='firered_vad',
                role='voice_activity', reason=log[-1600:], execution=error.vad_execution)
        raise error
    try:
        payload = json.loads(Path(output_path).read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"{model_id} worker produced no valid output: {exc}") from exc
    from twobyteasr.recognition.cache import record_run_event
    count = len(payload.get("results", [])) if isinstance(payload, dict) else 0
    if model_id == 'firered_vad':
        record_run_event('MODEL_COMPLETED', model_id='firered_vad', backend='firered_vad',
            role='voice_activity', segment_count=len(payload.get('regions',[])), execution=payload.get('execution',{}))
    if model_id in {'diarizen','vibevoice_1_5b','vibevoice_7b'}:
        record_run_event('optional_worker_result',model_id=model_id,revision=payload.get('revision'),
            role=worker_identity['role'],interval_count=len(payload.get('intervals',[])),text_count=count,
            native_chunk_count=len(payload.get('chunks',[])),application_sessions=payload.get('application_sessions'),
            timing_precision=payload.get('timing_precision'),resources=payload.get('resources'),
            peak_allocated_vram_bytes=payload.get('peak_allocated_vram_bytes'),network_disabled=payload.get('network_disabled'))
    alignment_samples = _parse_firered_alignment_telemetry(stdout) if model_id == "FIRERED" else []
    forced_align_error = bool(
        model_id == "FIRERED"
        and "forced_align" in (stderr or "")
        and "RuntimeError" in (stderr or "")
    )
    if model_id == "FIRERED":
        record_run_event('firered_performance',load_ms=payload.get('load_ms'),
            inference_ms=payload.get('inference_ms'),worker_elapsed_ms=elapsed_ms,
            **dict(payload.get('telemetry') or {}))
        record_run_event(
            "FIRERED_RAW_SCHEMA",
            producer="firered_aed_worker",
            consumer="firered_adapter",
            shape=schema_shape(payload),
            raw_result_count=count,
        )
    record_run_event(
        f"{model_id.upper()}_PROCESS",
        **({
            "FIRERED_PYTHON_EXECUTABLE": command[0],
            "FIRERED_ENTRYPOINT": entrypoint,
            "FIRERED_MODEL_PATH": model_path,
            "FIRERED_DEVICE": worker_device,
            "FIRERED_CUDA_AVAILABLE": worker_cuda,
            "FIRERED_GPU_NAME": "",
            "FIRERED_AUDIO_INPUT": audio_input,
            "FIRERED_AUDIO_DURATION": 0.0,
            "FIRERED_PROCESS_PID": process.pid,
            "FIRERED_PROCESS_START": started_wall,
            "FIRERED_STDOUT": (stdout or "")[-4000:],
            "FIRERED_STDERR": (stderr or "")[-4000:],
            "FIRERED_RAW_RESULT_COUNT": count,
            "FIRERED_PARSED_SEGMENT_COUNT": count,
            "FIRERED_ALIGNMENT_DTYPE_SAMPLES": alignment_samples,
            "FIRERED_FORCED_ALIGN_ERROR": forced_align_error,
        } if model_id == "FIRERED" else {
            'pid':process.pid,'device':'network','elapsed_ms':elapsed_ms,'result_rows':count,
            'owned_process_exited':process.poll() is not None,
        } if model_id == 'PRIMARY_API' else {
            "QWEN_PYTHON_EXECUTABLE": command[0],
            "QWEN_WORKER_ENTRYPOINT": entrypoint,
            "QWEN_MODEL_PATH": model_path,
            "QWEN_DEVICE": worker_device,
            "QWEN_CUDA_AVAILABLE": worker_cuda,
            "QWEN_GPU_NAME": "",
            "QWEN_INPUT_CHUNK_COUNT": count,
            "QWEN_PROCESS_PID": process.pid,
            "QWEN_MODEL_LOAD_MS": float(payload.get("load_ms", 0.0) or 0.0),
            "QWEN_INFERENCE_MS": float(payload.get("inference_ms", elapsed_ms) or elapsed_ms),
            "QWEN_RAW_RESULT_COUNT": count,
            "QWEN_PARSED_RESULT_COUNT": count,
            "QWEN_STDERR": (stderr or "")[-4000:],
        }),
    )
    if forced_align_error:
        record_run_event(
            "FIRERED_FORCED_ALIGN_FAILURE",
            producer="fireredasr_aed",
            consumer="firered_adapter",
            alignment_samples=alignment_samples,
            stderr_tail=(stderr or "")[-4000:],
        )
        from .firered_checkpoints import VERSION
        rows=payload.get('results',[])
        if not rows or any(row.get('evidence_version')!=VERSION for row in rows):
            raise RuntimeError(
                "FireRed forced alignment failed; refusing unlabelled timing: "
                + (stderr or "")[-1000:])
    if model_id == 'FIRERED' and isinstance(payload,dict) and payload.get('results'):
        from collections import Counter
        counts=Counter(row.get('alignment_status','unknown') for row in payload['results'])
        record_run_event('FIRERED_ALIGNMENT_STATUS',counts=dict(counts),
            status='aligned' if set(counts)=={'aligned'} else 'degraded',
            reason='' if set(counts)=={'aligned'} else '部分 FireRed 窗口没有真实字级对齐；已隔离估计时间，保留转写文本。',
            untrusted_window_ids=[r.get('segment_id') for r in payload['results'] if r.get('alignment_status')!='aligned'],
            estimated_windows=sum(n for key,n in counts.items() if key!='aligned'))
    return payload


def _parse_firered_alignment_telemetry(stdout):
    """Extract bounded dtype evidence emitted at FireRed's alignment boundary."""
    markers = ("[2BYTEASR_FIRERED_ALIGN_DTYPE] ", "[2BYTEASR_FIRERED_AED] ")
    samples = []
    for line in (stdout or "").splitlines():
        marker = next((item for item in markers if line.startswith(item)), None)
        if marker is None:
            continue
        try:
            value = json.loads(line[len(marker):])
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict) and (value.get("event") == "align_dtype" or "log_probs_dtype" in value):
            samples.append(value)
    return samples[-8:]


def _transcribe_firered_worker(audio, audio_seconds, firered_dir, *, speech_regions=None, beam_size=3, review_plan=None,
                               recheck_silence=False, local_check=False, windows=None):
    """``recheck_silence``: FireRed's words are the answer here, not evidence beside another
    recognizer, so a window it gave up on is heard again (firered_silence_recheck).

    ``windows``: only these (start, end) seconds, each decoded on its own; returns one
    result per window. They may overlap, so the main grid's rule (each overlap belongs to
    one window) must not see them together: it would drop words both windows heard."""
    from .cache import media_cache_context, file_digest
    from .run_context import get_runtime_context
    from twobyteasr.model_integrity import locked_model
    from .firered_checkpoints import fingerprint
    from .worker_pcm import mapped_source
    import hashlib
    import numpy as np

    runtime = _main_worker_python()
    worker = os.path.join(os.path.abspath(SCRIPT_DIR), "firered_aed_worker.py")
    if not os.path.isfile(runtime) or not os.path.isfile(worker):
        raise RuntimeError(f"FireRed worker runtime missing: python={runtime}, worker={worker}")
    with tempfile.TemporaryDirectory(prefix="firered_aed_worker_") as temp_dir:
        segmentation_started=time.perf_counter()
        jobs = []
        offset = 0.0
        chunk_index = 0
        pcm_path, pcm_base = mapped_source(audio)
        vad_regions = [(row["start"], row["end"]) for row in (speech_regions or ())
                       if row.get("detector") == "firered_vad"]
        from .firered_api_review import full_grid,prepare_sparse,trusted_vad,silent_window
        sparse=review_plan is not None and review_plan.mode=='gap_only'
        grid=list(windows) if windows else list(full_grid(audio_seconds,FIRERED_CHUNK_SECONDS,FIRERED_CHUNK_STEP_SECONDS))
        verified=trusted_vad(speech_regions,audio_seconds)
        if sparse:jobs=prepare_sparse(audio,review_plan,temp_dir,check=_raise_if_queue_cancelled)
        for offset,end in (() if sparse else grid):
            _raise_if_queue_cancelled()
            chunk_index += 1
            first, last = round(offset * AUDIO_SAMPLE_RATE), round(end * AUDIO_SAMPLE_RATE)
            samples = audio[first:last]
            job = dict(segment_id=chunk_index, offset=offset, duration=end - offset)
            # Parallel AED can skip exact PCM16 silence independently. With
            # trusted VAD, also avoid near-zero windows outside speech.
            if silent_window(samples, any(a < end and offset < b for a,b in vad_regions) if verified else False, verified):
                job.update(silent=True, audio_sha256="silence")
            elif pcm_path:
                digest = hashlib.sha256(memoryview(samples)).hexdigest()
                job.update(path=pcm_path, sample_offset=pcm_base + first, samples=last-first,
                           sample_rate=AUDIO_SAMPLE_RATE, pcm_sha256=digest, audio_sha256="pcm-f32:" + digest)
            else:
                path = os.path.join(temp_dir, f"chunk_{chunk_index:04d}.wav")
                write_pcm16_wav(path, samples)
                job.update(path=path, audio_sha256=file_digest(path))
            jobs.append(job)
        manifest = os.path.join(temp_dir, "manifest.json")
        output = os.path.join(temp_dir, "results.json")
        context=get_runtime_context()
        cache=media_cache_context(context.media_path) if context.media_path and not local_check else None
        checkpoint_identity=dict(version=1,model=locked_model('firered_aed'),worker_sha256=file_digest(worker),beam_size=int(beam_size),
                                 decoder_revision='aed-self-kv-active-beams-v2',review_scope='gap_only' if sparse else 'full')
        checkpoint_root=str(Path(cache['cache_dir'])/'firered-windows'/fingerprint(checkpoint_identity)) if cache else ''
        if local_check:
            checkpoint_root = ''
        if not local_check and context.long_pipeline is not None:context.long_pipeline.set_timeline_plan(jobs)
        Path(manifest).write_text(json.dumps({"jobs": jobs, 'checkpoint_root':checkpoint_root,
            'checkpoint_identity':checkpoint_identity, 'silence_recheck':bool(recheck_silence)}, ensure_ascii=False), encoding="utf-8")
        from .cache import record_run_event
        record_run_event('firered_audio_prepared',elapsed_ms=round((time.perf_counter()-segmentation_started)*1000,3),
            chunk_count=len(jobs), audio_seconds=audio_seconds, coverage='vad_gaps' if sparse else 'full_audio',
            full_grid_windows=len(grid), review_mode='仅缺口快速补查' if sparse else '精密全片',
            silent_windows=sum(bool(job.get('silent')) for job in jobs),
            shared_pcm=bool(pcm_path), batch_size='adaptive')
        payload = _run_isolated_asr_worker(
            python_utf8_command([runtime, '-I', worker, "--manifest", manifest, "--output", output, "--model-dir", firered_dir, "--beam-size", str(beam_size)]),
            output, model_id="FIRERED", audio_input="shared_audio", model_path=firered_dir,
            entrypoint="firered_aed_worker.py",
            # A hang guard only: the start-up and two seconds of work for each second asked.
            **({"tail_check": True, "timeout_seconds": 75+2*sum(b-a for a, b in windows or ())} if local_check else {}),
        )
        # Live prefixes have a separate normalization path. This is the final receipt.
        if not sparse:
            worker_windows(payload.get("results"), jobs, "firered_aed_worker")
        if windows:
            answers = {row.get('segment_id'): row for row in payload.get('results') or ()}
            return [normalize_firered_worker_result({'results': [answers[job['segment_id']]]}, [job],
                                                    producer="firered_aed_worker", consumer="firered_adapter")
                    if job['segment_id'] in answers else {'segments': []} for job in jobs]
        from .firered_api_review import sparse_result
        normalized = sparse_result(payload,jobs) if sparse else normalize_firered_worker_result(
            payload,
            jobs,
            producer="firered_aed_worker",
            consumer="firered_adapter",
        )
        from twobyteasr.recognition.cache import record_run_event
        record_run_event(
            "FIRERED_NORMALIZED_SCHEMA",
            producer="firered_adapter",
            consumer="firered_timeline",
            shape=schema_shape(normalized),
            normalized_segment_count=len(normalized["segments"]),
        )
        actual=payload.get('telemetry') or {}
        from .firered_silence_recheck import counts
        rechecked, recovered = counts(payload.get('results') or ())
        record_run_event('firered_tail_completed' if local_check else 'firered_review_completed',
            mode='tail' if local_check else 'gap_only' if sparse else 'full',
            full_grid_windows=len(grid),scheduled_windows=len(jobs),computed_windows=actual.get('computed_chunks',0),
            silent_windows=sum(bool(j.get('silent')) for j in jobs),reused_windows=actual.get('reused_chunks',payload.get('reused_chunks',0)),
            avoided_input_windows=max(0,len(grid)-len(jobs)) if sparse else sum(bool(j.get('silent')) for j in jobs),
            mapped_segments=len(normalized['segments']),
            untrusted_windows=len(normalized.get('metadata',{}).get('unusable_windows',())),
            source_gap_count=len(review_plan.gaps) if sparse else None,
            silence_rechecked_windows=rechecked, silence_recovered_windows=recovered,
            processed_seconds=round(sum(j['duration'] for j in jobs if not j.get('silent')),3))
        if jobs and all(j.get('silent') for j in jobs):
            normalized['metadata']['no_speech_windows']=True
        seam_readings = recheck_silence and normalized.get("metadata", {}).get("overlap_words")
        if not normalized["segments"] and not seam_readings and not sparse and not all(j.get('silent') for j in jobs):
            minutes, seconds = divmod(round(audio_seconds), 60)
            raise NoRecognizedTextError(
                f"FireRed 听完了{f' {minutes} 分' if minutes else ''} {seconds} 秒的音频，没有认出任何说话内容。"
                "请确认这段音频里有人说话，并且人声没有被游戏声或音乐盖住。")
        return normalized


def _transcribe_qwen_worker(audio, chunks, model_path, *, context, evidence_root, automatic_language=False,
                            private_context=False):
    """One managed-worker protocol for source and frozen Qwen evidence."""
    import numpy as np
    from .speaker_evidence import save_speaker_evidence

    runtime = _main_worker_python()
    worker = os.path.join(os.path.abspath(SCRIPT_DIR), "qwen_asr_worker.py")
    if not os.path.isfile(runtime) or not os.path.isfile(worker):
        raise RuntimeError(f"Qwen worker runtime missing: python={runtime}, worker={worker}")
    from twobyteasr.subtitle_rules.language_rules import qwen_language_name, active_task_language, EN, JA, KO
    task_language = active_task_language() or getattr(get_runtime_context(), "requested_language", "zh")
    if automatic_language:
        task_language = 'auto'
    policy = {"version": "qwen-worker-shared-float32-v1",
        "batch_size": max(1, min(12, int(_legacy_runtime_value("QWEN_ASR_BATCH_SIZE", QWEN_ASR_BATCH_SIZE)))),
        "max_new_tokens": int(_legacy_runtime_value("QWEN_ASR_MAX_NEW_TOKENS", QWEN_ASR_MAX_NEW_TOKENS)),
        "sample_rate": AUDIO_SAMPLE_RATE, "audio_format": "float32-mono-npy-v1",
        # Chinese for Chinese tasks (unchanged), Japanese / English / Korean for those, None = identify.
        "language": qwen_language_name(task_language), "generation_evidence": True}
    prepared_context = context
    if task_language not in ("zh", "", None) and task_language != "auto":
        # The context is a Chinese terminology hint; it must not steer any other language.
        context = ""
    record_run_event("asr_terminology_input", backend="qwen3_worker", model="Qwen3-ASR",
        method="context_hint", native_hotwords=False, context_sent=bool(context),
        prepared_context_characters=len(prepared_context),
        context_policy='language_scoped_terminology_hint' if context else 'independent_acoustic_reference',
        context_omission_reason='non_chinese_hint_intentionally_omitted' if prepared_context and not context else None,
        **_qwen_context_receipt(context))
    with tempfile.TemporaryDirectory(prefix="qwen_asr_worker_") as temp_dir:
        jobs = []
        for index, chunk in enumerate(chunks, 1):
            path = os.path.join(temp_dir, f"chunk_{index:04d}.npy")
            pcm = np.ascontiguousarray(chunk["audio"][0], dtype=np.float32)
            if pcm.ndim != 1 or not np.isfinite(pcm).all():
                raise RuntimeError("Qwen worker requires finite mono float32 PCM")
            np.save(path, pcm, allow_pickle=False)
            jobs.append({"segment_id": index, "path": path, "start": chunk["start"], "end": chunk["end"],
                "context": context, "samples": int(pcm.size),
                "pcm_sha256": hashlib.sha256(pcm.tobytes()).hexdigest()})
        manifest = os.path.join(temp_dir, "manifest.json")
        output = os.path.join(temp_dir, "results.json")
        Path(manifest).write_text(json.dumps({"jobs": jobs, "policy": policy}, ensure_ascii=False), encoding="utf-8")
        payload = _run_isolated_asr_worker(
            python_utf8_command([runtime, '-I', worker, "--manifest", manifest, "--output", output, "--model-dir", model_path]),
            output, model_id="QWEN3-ASR", audio_input="shared_audio", model_path=model_path,
            entrypoint="qwen_asr_worker.py")
        values = payload.get("results", []) if isinstance(payload, dict) else []
        audit = {"policy": policy, "context": context, **_qwen_context_receipt(context),
            "worker_sha256": hashlib.sha256(Path(worker).read_bytes()).hexdigest(),
            "jobs": [{k: v for k, v in j.items() if k not in {"path", "context"}} for j in jobs],
            "raw_worker_payload": payload}
        if private_context:
            audit.pop("context", None)
        save_speaker_evidence(evidence_root, "qwen-native-windows", audit)
        if not isinstance(values, list) or any(not isinstance(v, dict) or type(v.get("segment_id")) is not int for v in values) or len(values) != len(jobs) or [v.get("segment_id") for v in values] != [j["segment_id"] for j in jobs]:
            raise RuntimeError("Qwen worker returned missing, reordered or duplicate windows")
        if payload.get("policy") != policy:
            raise RuntimeError("Qwen worker generation policy receipt mismatch")
        for value, job in zip(values, jobs):
            if any(value.get(name) != job[name] for name in ("samples", "pcm_sha256", "start", "end")) or value.get("context_sha256") != hashlib.sha256(job["context"].encode("utf8")).hexdigest():
                raise RuntimeError("Qwen worker PCM, range or context receipt mismatch")
        record_run_event("qwen_native_windows", policy=policy, window_count=len(jobs),
            context_sha256=audit["context_sha256"], worker_sha256=audit["worker_sha256"],
            evidence_path=str(Path(evidence_root) / "qwen-native-windows.json"))
        references = []
        from .qwen_generation import generation_incomplete
        echoes = [dict(value["prompt_echo"], start=chunk["start"], end=chunk["end"])
                  for chunk, value in zip(chunks, values) if value.get("prompt_echo")]
        if echoes:
            record_run_event("qwen_prompt_echo", backend="qwen3_worker", window_count=len(jobs), windows=echoes)
        for chunk, value in zip(chunks, values):
            if generation_incomplete(value.get('generation')):
                record_run_event('qwen_window_incomplete', source_window_id=value['segment_id'],
                    start=chunk['start'], end=chunk['end'], generation=value['generation'],
                    action='raw_diagnostic_retained; no_independent_vote')
                continue
            text = _worker_text(value.get('text'), 'qwen_local')
            if content_only(text):
                references.append({"start": chunk.get("speech_start", chunk["start"]),
                    "end": chunk.get("speech_end", chunk["end"]), "text": text,
                    "timestamp_source": "vad_window", "decoder_window": [chunk["start"], chunk["end"]],
                    "confidence": float(value.get("confidence", 0.0) or 0.0),
                    "language": str(value.get("language") or ""),
                    "generation": value.get('generation', {}), "source_window_id":value['segment_id']})
        if not references:
            if all(isinstance(v.get("text"), str) and not v["text"].strip()
                   and not generation_incomplete(v.get("generation")) for v in values):
                raise NoRecognizedTextError("Qwen3-ASR 没有生成有效文字。")
            raise RuntimeError("Qwen worker returned no parsed text")
        return references


def _transcribe_funasr_worker(model_key, chunks, *, native=False, sound_frames=False):
    """Frozen-mode FunASR route: one main-venv subprocess for all chunks.

    ``sound_frames``: SenseVoice also returns its CTC scores per chunk (sound_evidence.py)."""
    from twobyteasr.system.runtime_registry import resolve_runtime_python

    source = resolve_funasr_local_source(model_key)
    if not source:
        raise RuntimeError(f"{model_key} 未完整安装，请先在模型工坊下载。")
    runtime = _main_worker_python()
    worker = os.path.join(os.path.abspath(SCRIPT_DIR), "sensevoice_worker.py")
    if not os.path.isfile(runtime) or not os.path.isfile(worker):
        raise RuntimeError(f"{model_key} worker runtime missing: python={runtime}, worker={worker}")
    with tempfile.TemporaryDirectory(prefix="funasr_worker_") as temp_dir:
        jobs = []
        for index, chunk in enumerate(chunks, 1):
            path = os.path.join(temp_dir, f"chunk_{index:04d}.wav")
            write_pcm16_wav(path, chunk["audio"][0])
            jobs.append(
                {
                    "segment_id": index,
                    "path": path,
                    "start": chunk["start"],
                    "end": chunk["end"],
                }
            )
        manifest = os.path.join(temp_dir, "manifest.json")
        output = os.path.join(temp_dir, "results.json")
        Path(manifest).write_text(
            json.dumps({"model_key": model_key, "jobs": jobs, "sound_frames": bool(sound_frames),
                        "language": get_runtime_context().requested_language}, ensure_ascii=False),
            encoding="utf-8",
        )
        payload = _run_isolated_asr_worker(
            [
                runtime, "-I", "-X", "utf8", worker,
                "--manifest", manifest, "--output", output,
                "--model-key", model_key, "--model-dir", source,
            ],
            output, model_id="SENSEVOICE", audio_input="shared_audio", model_path=source,
            entrypoint="sensevoice_worker.py",
        )
        values = payload.get("results", []) if isinstance(payload, dict) else []
        if isinstance(values, list) and len(values) != len(chunks):
            raise RuntimeError(f"{model_key} worker returned {len(values)} of {len(chunks)} results")
        values = worker_windows(values, jobs, model_key)
        if native:
            for value in values:
                _worker_text(value.get("text"), model_key)
            return values
        references = []
        for chunk, value in zip(chunks, values):
            text = re.sub(r"<\|[^|>]+\|>", "", _worker_text(value.get('text'), model_key)).strip()
            if content_only(text):
                references.append(
                    {
                        "start": chunk.get("speech_start", chunk["start"]),
                        "end": chunk.get("speech_end", chunk["end"]),
                        "text": text,
                        "source": model_key,
                    }
                )
        if not references:
            if len(values) != len(chunks):
                raise RuntimeError(f"{model_key} worker returned {len(values)} of {len(chunks)} results")
            raise NoRecognizedTextError(f"{model_key} worker returned no parsed text")
        return references


def transcribe_firered_reference(audio_source, audio_seconds, *, beam_size=3, force=False, speech_regions=None, review_plan=None,
                                 recheck_silence=False):
    """FireRed 提供第二份文字证据和可信边界，不直接覆盖主转写。"""
    use_firered = bool(
        _legacy_runtime_value(
            "USE_FIRERED_BOUNDARY_REFINEMENT", USE_FIRERED_BOUNDARY_REFINEMENT
        )
    )
    backend = str(_legacy_runtime_value("FIRERED_ASR_BACKEND", FIRERED_ASR_BACKEND))
    if (not use_firered or backend != "local") and not force:
        return []
    from twobyteasr.runtime_paths import resolve_model_dir

    firered_dir = str(resolve_model_dir("FireRedASR2-AED"))
    if not os.path.isdir(FIRERED_SOURCE_DIR) or not os.path.isdir(firered_dir):
        raise RuntimeError(
            f"FireRed-AED runtime missing: source={FIRERED_SOURCE_DIR!r}, model={firered_dir!r}"
        )
    # The worker also serves a Mac run from source: it picks the Apple GPU (2026-10-14).
    # Only the worker can listen to a silent window again (2026-12-11).
    if (recheck_silence or getattr(sys, "frozen", False) or str(_legacy_runtime_value('PRIMARY_ASR_BACKEND','')) == 'api'
            or sys.platform == 'darwin'):
        audio = audio_source if not isinstance(audio_source, (str, bytes, os.PathLike)) else decode_audio_to_array(audio_source)
        try:
            return _transcribe_firered_worker(audio, min(float(audio_seconds), len(audio) / AUDIO_SAMPLE_RATE),
                                               firered_dir, speech_regions=speech_regions, beam_size=beam_size,
                                               recheck_silence=recheck_silence, **({'review_plan':review_plan} if review_plan is not None else {}))
        finally:
            if isinstance(audio_source, (str, bytes, os.PathLike)):
                del audio
    print("   加载 FireRedASR2-AED，辅助校准字级首尾边界...")
    import gc
    import torch

    if not _cuda_runtime_ready():
        raise RuntimeError("FireRed-AED requires a usable CUDA runtime")

    if FIRERED_SOURCE_DIR not in sys.path:
        sys.path.insert(0, FIRERED_SOURCE_DIR)

    with _TORCH_PATCH_LOCK:
        # FireRedASR2-AED 在 bf16 下不稳定，强制 FP16；
        # 捕获与替换都在锁内，避免并发线程把已替换的 lambda 当成"原值"。
        original_bf16_check = torch.cuda.is_bf16_supported
        torch.cuda.is_bf16_supported = lambda: False
    model = None
    audio = None
    runtime_started_wall = time.time()
    owns_audio = isinstance(audio_source, (str, bytes, os.PathLike))
    try:
        from twobyteasr.model_integrity import verify_model_files

        verify_model_files("firered_aed", firered_dir)
        from .native_tokenizer_paths import prepare_sentencepiece_unicode_paths
        prepare_sentencepiece_unicode_paths()
        from fireredasr2s.fireredasr2 import FireRedAsr2, FireRedAsr2Config

        audio = (
            decode_audio_to_array(audio_source)
            if owns_audio
            else audio_source
        )
        decoded_seconds = len(audio) / AUDIO_SAMPLE_RATE
        audio_seconds = min(float(audio_seconds), decoded_seconds)

        config = FireRedAsr2Config(
            use_gpu=True,
            use_half=True,
            beam_size=max(1, min(8, int(beam_size))),
            nbest=1,
            decode_max_len=0,
            softmax_smoothing=1.25,
            aed_length_penalty=0.6,
            eos_penalty=1.0,
            return_timestamp=True,
        )
        model = FireRedAsr2.from_pretrained("aed", firered_dir, config)
        windows = []
        with tempfile.TemporaryDirectory(prefix="asr_firered_") as temp_dir:
            offset = 0.0
            chunk_index = 0
            while offset < audio_seconds - 0.01:
                _raise_if_queue_cancelled()
                chunk_index += 1
                chunk_end = min(audio_seconds, offset + FIRERED_CHUNK_SECONDS)
                is_first = chunk_index == 1
                is_last = chunk_end >= audio_seconds - 0.01
                owned_start = 0.0 if is_first else offset + 1.0
                owned_end = float("inf") if is_last else offset + FIRERED_CHUNK_SECONDS - 1.0
                chunk_path = os.path.join(temp_dir, f"chunk_{chunk_index:04d}.wav")
                start_sample = int(round(offset * AUDIO_SAMPLE_RATE))
                end_sample = int(round(chunk_end * AUDIO_SAMPLE_RATE))
                from .firered_api_review import trusted_vad,silent_window
                verified=trusted_vad(speech_regions,audio_seconds)
                if silent_window(audio[start_sample:end_sample],any(
                        r.get('detector')=='firered_vad' and r['start']<chunk_end and r['end']>offset
                        for r in speech_regions) if verified else False,verified):
                    if is_last:break
                    offset+=FIRERED_CHUNK_STEP_SECONDS
                    continue
                write_pcm16_wav(chunk_path, audio[start_sample:end_sample])
                result = model.transcribe(
                    [f"chunk_{chunk_index:04d}"], [chunk_path]
                )[0]
                from .asr_schema import firered_text, owned_window_tokens
                usable = firered_text(result.get("text")) and result.get("decode_stop") not in {"degenerate", "length_limit"}
                windows.append((dict(offset=offset, duration=chunk_end - offset, owned_start=owned_start, owned_end=owned_end),
                                result if usable else {}))
                if is_last:
                    break
                offset += FIRERED_CHUNK_STEP_SECONDS
        tokens = owned_window_tokens(windows) if windows else []

        from twobyteasr.recognition.cache import record_run_event
        record_run_event(
            "FIRERED_RAW_SCHEMA",
            producer="fireredasr2s.FireRedAsr2.transcribe",
            consumer="firered_adapter",
            shape=schema_shape(tokens),
            raw_result_count=len(tokens),
        )
        normalized_result = canonical_result_from_segments(
            tokens,
            producer="fireredasr2s.FireRedAsr2.transcribe",
            consumer="firered_adapter",
            backend="firered",
            provenance={"normalization": "in_process_timestamp_tokens_to_asr_result"},
        )
        record_run_event(
            "FIRERED_NORMALIZED_SCHEMA",
            producer="firered_adapter",
            consumer="firered_timeline",
            shape=schema_shape(normalized_result),
            normalized_segment_count=len(tokens),
        )
        record_run_event(
            "FIRERED_RUNTIME",
            FIRERED_PYTHON_EXECUTABLE=sys.executable,
            FIRERED_ENTRYPOINT="fireredasr2s.fireredasr2.FireRedAsr2.transcribe",
            FIRERED_MODEL_PATH=firered_dir,
            FIRERED_DEVICE="cuda:0",
            FIRERED_CUDA_AVAILABLE=True,
            FIRERED_GPU_NAME="",
            FIRERED_AUDIO_INPUT=str(audio_source) if owns_audio else "shared_audio",
            FIRERED_AUDIO_DURATION=round(float(audio_seconds), 3),
            FIRERED_PROCESS_PID=os.getpid(),
            FIRERED_PROCESS_START=runtime_started_wall,
            FIRERED_STDOUT="",
            FIRERED_STDERR="",
            FIRERED_RAW_RESULT_COUNT=len(tokens),
            FIRERED_PARSED_SEGMENT_COUNT=len(tokens),
        )
        print(f"   [完成] FireRed：{len(tokens)} 个候选字词边界。")
        return normalized_result
    except CancelledError:
        raise
    except Exception as exc:
        print(f"   [警告] FireRed-AED 识别失败：{exc}")
        try:
            from twobyteasr.recognition.cache import record_run_event
            record_run_event(
                "FIRERED_RUNTIME",
                FIRERED_PYTHON_EXECUTABLE=sys.executable,
                FIRERED_ENTRYPOINT="fireredasr2s.fireredasr2.FireRedAsr2.transcribe",
                FIRERED_MODEL_PATH=firered_dir,
                FIRERED_DEVICE="cuda:0",
                FIRERED_CUDA_AVAILABLE=False,
                FIRERED_GPU_NAME="",
                FIRERED_AUDIO_INPUT=str(audio_source) if owns_audio else "shared_audio",
                FIRERED_AUDIO_DURATION=round(float(audio_seconds), 3),
                FIRERED_PROCESS_PID=os.getpid(),
                FIRERED_PROCESS_START=runtime_started_wall,
                FIRERED_STDOUT="",
                FIRERED_STDERR=f"{type(exc).__name__}: {exc}",
                FIRERED_RAW_RESULT_COUNT=0,
                FIRERED_PARSED_SEGMENT_COUNT=0,
            )
        except Exception:
            pass
        raise RuntimeError(f"FireRed-AED inference failed: {type(exc).__name__}: {exc}") from exc
    finally:
        with _TORCH_PATCH_LOCK:
            torch.cuda.is_bf16_supported = original_bf16_check
        if model is not None:
            del model
        if owns_audio and audio is not None:
            del audio
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def tokens_to_reference_chunks(tokens, speech_regions, *, source):
    """Group word/token timestamps into the common ASR chunk contract."""
    cleaned_tokens = sorted(
        (
            {
                **item,
                "start": float(item.get("start", 0.0)),
                "end": float(item.get("end", 0.0)),
                "text": str(item.get("text", "")),
            }
            for item in (tokens or [])
            if content_only(str(item.get("text", "")))
            and float(item.get("end", 0.0)) > float(item.get("start", 0.0))
        ),
        key=lambda item: (item["start"], item["end"]),
    )
    if not cleaned_tokens:
        return []
    regions = [
        (float(item.get("start", 0.0)), float(item.get("end", 0.0)))
        for item in (speech_regions or [])
        if float(item.get("end", 0.0)) > float(item.get("start", 0.0))
    ]
    if not regions:
        regions = [(cleaned_tokens[0]["start"], cleaned_tokens[-1]["end"])]
    # Assign each token once, even when VAD windows nest or share an edge.
    # Keep the spoken order and genuine repeats. A token outside every VAD
    # region remains an independent reference, as before.
    from bisect import bisect_right
    from itertools import groupby
    starts, ends = [], []
    for start, end in sorted(regions):
        if not ends or end > ends[-1]:
            starts.append(start)
            ends.append(end)

    def owner(token):
        midpoint = (token["start"] + token["end"]) / 2.0
        index = bisect_right(ends, midpoint)
        return index if index < len(starts) and starts[index] <= midpoint else None

    def chunk(matches):
        join = _join_word_texts if source == "paraformer-primary" else "".join
        return dict(start=matches[0]["start"], end=max(item["end"] for item in matches),
                    text=clean_subtitle_text(join(item["text"] for item in matches)),
                    source=source, tokens=matches)

    chunks = []
    for index, group in groupby(cleaned_tokens, key=owner):
        if index is None:
            chunks.extend(chunk([token]) for token in group)
        else:
            chunks.append(chunk(list(group)))
    return chunks


def transcribe_primary_reference(
    backend,
    audio_path,
    speech_regions,
    shared_audio,
    audio_seconds,
):
    """Run a non-MOSS primary backend and return normalized timed text chunks."""
    backend = str(backend or "moss")
    if backend != 'api':
        from .asr_capabilities import issue
        problem = issue(backend, get_runtime_context().requested_language)
        if problem:
            raise ValueError(problem)
    if backend == 'glm_asr_nano':
        return transcribe_glm_reference(shared_audio,speech_regions)
    if backend == 'haas_ja':
        from .haas_backend import transcribe
        task = get_runtime_context()
        cache_dir = media_cache_context(audio_path)['cache_dir']
        return transcribe(shared_audio, speech_regions, task, cache_dir=cache_dir)
    if backend in {'cohere_transcribe', 'cohere_transcribe_nano'}:
        from . import cohere_backend
        return cohere_backend.transcribe(backend, shared_audio, speech_regions, get_runtime_context())
    if backend == 'canary_qwen':
        return _transcribe_dedicated_reference('canary','Canary','canary-qwen-2.5b','canary_asr_worker.py',shared_audio,speech_regions)
    if backend in {'vibevoice_1_5b','vibevoice_7b'}:
        raise RuntimeError('VibeVoice-ASR-Streaming 已移除，请在模型工坊选择现有主力模型。')
    if backend == "firered":
        try:
            result = transcribe_firered_reference(shared_audio, audio_seconds, force=True, recheck_silence=True)
        except NoRecognizedTextError as exc:
            raise NoRecognizedTextError(f"{exc}如果确实有人说话，请换一个主力转写模型再试。") from exc
        from .firered_pause import primary_rows
        return primary_rows(shared_audio, AUDIO_SAMPLE_RATE, result, speech_regions)
    if backend == "firered_llm":
        return transcribe_firered_llm_reference(
            audio_path, speech_regions, shared_audio
        )
    if backend == "paraformer":
        tokens = transcribe_paraformer_timeline(shared_audio, force=True)
        from .paraformer_pause import primary_rows
        return primary_rows(shared_audio, tokens, AUDIO_SAMPLE_RATE, speech_regions)
    if backend in {"mlx_qwen3_asr", "mlx_qwen3_asr_1_7b"}:
        from .mlx_backend import transcribe_reference
        from twobyteasr.subtitle_rules.language_rules import qwen_language_name, active_task_language
        return transcribe_reference(shared_audio, speech_regions, backend=backend,
                                    language=qwen_language_name(active_task_language()))
    mapped = "local" if backend == "qwen_local" else backend
    task = get_runtime_context()
    recovery_policy = (task.recognition_snapshot or {}).get('language_recovery_policy') or {}
    if recovery_policy.get('reuse_candidates'):
        from .candidate_reprocess import replay_rows
        return replay_rows(shared_audio, task)
    if backend == 'qwen_local' and recovery_policy.get('explicit_local_range'):
        import numpy as np
        from .cache import record_run_event
        from ..subtitle_rules.language_rules import qwen_language_name
        from .local_language_recovery import recognize_range
        from .transcript_acceptance import digest, recovered_rows
        candidate = task.language_recovery_result
        if candidate is None and recovery_policy.get('accepted_result_path'):
            candidate = json.loads(Path(recovery_policy['accepted_result_path']).read_text('utf8'))
        if candidate is not None:
            from .alignment_audio import cached_pcm_digest
            expected = cached_pcm_digest(shared_audio)
            if candidate['identity']['pcm_sha256'] != expected:
                raise RuntimeError('已恢复结果与当前范围音频不同，请重新识别该范围')
            if (candidate['policy'].get('language') != qwen_language_name(task.requested_language)
                    or any((r.get('generation') or {}).get('token_limit_reached') for r in candidate['rows'])):
                raise RuntimeError('已有替代结果的语言或生成回执不匹配')
            record_run_event('local_language_recovery_reuse', attempt_id=candidate['attempt_id'],
                             model=candidate['model'], source='verified_local_asr_artifact')
        else:
            duration = len(shared_audio)
            probes = []
            for fraction in (.05, .5, .9):
                left = max(0, min(duration-8*16000, round(duration*fraction)))
                right = min(duration, left+12*16000)
                if right-left >= 6*16000:
                    probes.append((left,right))
            candidate = recognize_range(shared_audio,0,duration,language=task.requested_language,
                cache_root=Path(media_cache_context(audio_path)['cache_dir'])/'local-language',
                token=task.cancellation_token, acoustic_samples=probes, source_identity=task.media_identity,
                progress=lambda event: record_run_event('language_recovery_progress',
                    **{'worker_state' if k=='event' else k:v for k,v in event.items()}),
                retry=bool(recovery_policy.get('explicit_retry')))
        from .transcript_acceptance import register_candidate
        state = {'version':1,'identity':{'requested_language':task.requested_language},'ranges':[
            {'id':recovery_policy.get('conflict_id') or candidate['attempt_id'], 'start_sample':0,
             'end_sample':len(shared_audio),'start':0.,'end':len(shared_audio)/16000,'status':'pending','attempts':[]}]}
        # The captured captions are audio-time speaker clues; no ordinal/text mapping.
        offset = (task.recognition_snapshot.get('range_ms') or [0])[0]/1000
        intervals = [dict(start=c['start_ms']/1000-offset, end=c['end_ms']/1000-offset, speaker=c['speaker_id'])
                     for c in (task.recognition_snapshot.get('project') or {}).get('cues',[])]
        state = register_candidate(state,state['ranges'][0]['id'],candidate,speaker_intervals=intervals,
                                   require_acoustic=task.language_mode!='manual')
        if state['ranges'][0]['status'] != 'accepted':
            raise RuntimeError('自动声学样本没有确认所选语言；未替换原字幕，请检查音轨或选择实际语言')
        task.transcript_acceptance = state
        selected = copy.deepcopy(state['ranges'][0]['accepted_rows'])
        selected[0]['transcript_acceptance_receipt'] = copy.deepcopy(state)
        return selected
    if mapped in {"api", "local", "whisper_turbo", "sensevoice", "funasr_nano"}:
        rows = transcribe_qwen_reference(
            audio_path,
            speech_regions,
            shared_audio,
            backend_override=mapped,
        )
        for row in rows:
            row.setdefault("source", f"{backend}-primary")
        return rows
    raise RuntimeError(f"不支持的主力转写后端：{backend}")


def transcribe_glm_reference(audio, speech_regions):
    return _transcribe_dedicated_reference('glm_asr','GLM','GLM-ASR-Nano-2512','glm_asr_worker.py',audio,speech_regions)


def _transcribe_dedicated_reference(role, label, model_dir, worker_name, audio, speech_regions):
    from ..system.runtime_registry import resolve_runtime_python
    from ..runtime_paths import resolve_model_dir
    runtime=resolve_runtime_python(role)
    if not runtime or not os.path.isfile(runtime):
        raise RuntimeError(label+' 独立运行库未准备，请在模型工坊点击校验并修复。')
    source=str(resolve_model_dir(model_dir))
    worker=os.path.join(os.path.abspath(SCRIPT_DIR),worker_name)
    with tempfile.TemporaryDirectory(prefix=role+'_worker_') as directory:
        jobs=[]
        for region in speech_regions:
            cursor=float(region['start']);end=min(float(region['end']),len(audio)/AUDIO_SAMPLE_RATE)
            while cursor<end:
                stop=min(end,cursor+30)
                path=os.path.join(directory,f'chunk_{len(jobs):04d}.wav')
                write_pcm16_wav(path,audio[round(cursor*AUDIO_SAMPLE_RATE):round(stop*AUDIO_SAMPLE_RATE)])
                jobs.append(dict(path=path,start=cursor,end=stop));cursor=stop
        if not jobs:return []
        manifest=os.path.join(directory,'manifest.json');output=os.path.join(directory,'results.json')
        Path(manifest).write_text(json.dumps(dict(jobs=jobs)),'utf8')
        payload=_run_isolated_asr_worker([runtime,'-I',worker,'--manifest',manifest,'--output',output,'--model-dir',source],
            output,model_id=role.upper(),audio_input='shared_audio',model_path=source,entrypoint=worker_name)
        rows = worker_windows(payload.get("results"), jobs, role)
        for row in rows:
            if "start" not in row or "end" not in row:
                raise RuntimeError(label + " 工作进程缺少音频窗口时间。")
            _worker_text(row.get("text"), role)
        if not any(row["text"].strip() for row in rows):
            raise RuntimeError(label+' 正式 worker 未返回文字，请展开原始日志查看详情。')
        return rows


# subtitle_core 通过 `from twobyteasr.recognition.asr import *` 使用本模块实现；
# 反向注册保证 legacy 端访问到的也是这里的版本，避免循环导入下的两份实现分叉。
import subtitle_core as _core
for _name in __all__:
    setattr(_core, _name, globals()[_name])
del _core, _name
