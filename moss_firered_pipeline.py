import copy
import gc
import json
import math
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median

import numpy as np
import hashlib

from twobyteasr.recognition.time_window_index import TimeWindowIndex
from twobyteasr.recognition.worker_pcm import with_task_pcm
from twobyteasr.recognition.asr_schema import (
    ASR_RESULT_SCHEMA_VERSION,
    SchemaContractError,
    canonical_result_from_segments,
    flatten_segment_tokens,
    normalize_moss_result,
    schema_shape,
    validate_canonical_result,
    validate_flat_segments,
)

from twobyteasr.system.processes import (
    hidden_subprocess_kwargs,
    python_utf8_command,
    sanitized_child_environment,
    stop_process_tree,
    utf8_worker_environment,
)
from twobyteasr.recognition.run_context import get_runtime_context
from twobyteasr.recognition.service import CancelledError
from twobyteasr.recognition.pipeline_runtime import (
    complete_media_run,
    finalize_cues,
    prepare_pre_asr_audio,
    run_cloud_acoustic_lanes,
    run_parallel_stages,
)


PIPELINE_BUILD_ID = "2026.08.10-v7.18-asr-result-schema-v2"


_CANCELLATION_TOKEN = None


MOSS_MODEL = "OpenMOSS-Team/MOSS-Transcribe-Diarize"
MOSS_TIMEOUT_SECONDS = 7200
MOSS_NO_PROGRESS_TIMEOUT_SECONDS = 900
MOSS_CHUNK_SECONDS = 180.0
MOSS_CHUNK_OVERLAP_SECONDS = 20.0
# Faster than anyone speaks: (letters and digits, other characters), seconds each.
COPY_MIN_SECONDS_PER_CHARACTER = (0.03, 0.08)
MOSS_SINGLE_PASS_MAX_SECONDS = 210.0
MOSS_SPEAKER_PAD_SECONDS = 0.30
# Keep pathological FireRed token tails from becoming false sentence timing.
FIRERED_EFFECTIVE_TOKEN_OUTSIDE_TOLERANCE_SECONDS = 0.08
MOSS_OVERLAP_CONFLICT_SECONDS = 0.15
# 自动模式最多保留四位持续出现的主播；手动模式允许到六位。
# 二者分开，避免为了三主播直播而把大量一次性节目/角色声全部写入成片。
MOSS_AUTO_MAX_HOST_SPEAKERS = 4
MOSS_MAX_EXPECTED_SPEAKERS = 6
MOSS_HOST_MIN_SPAN_RATIO = 0.60  # Candidate timeline persistence; never voiceprint similarity.
MOSS_HOST_MIN_ACTIVE_BIN_RATIO = 0.75
FIRERED_LLM_MIN_GPU_GB = 15.5
# 走增量识别的主力后端。三十六轮起不含 "api"：增量层把整块 45s 当
# "语音区间"传入，25s 硬切块边界落在连续语流中间（时间戳劣化实录）；
# API 主力改走全量路径（先 VAD 再按真实区间 + 10s 切块）。
INCREMENTAL_PRIMARY_BACKENDS = {"qwen_local", "whisper_turbo", "sensevoice", "funasr_nano"}
SPEAKER_EMBEDDING_MIN_SIMILARITY = 0.42
SPEAKER_EMBEDDING_MAX_AUDIO_SECONDS = 14.0
REGISTERED_HOST_MIN_SIMILARITY = 0.55
REGISTERED_HOST_MIN_MARGIN = 0.05
REGISTERED_HOST_MIN_SEGMENTS = 2
TRANSIENT_HOST_MAX_LABEL_SEGMENTS = 3
TRANSIENT_HOST_MAX_DURATION_SECONDS = 2.20
TRANSIENT_HOST_MAX_CHARS = 8
TRANSIENT_HOST_MIN_CROSS_SPEAKER_OVERLAP = 0.12
TRANSIENT_HOST_NEARBY_PAD_SECONDS = 0.12
TRANSIENT_HOST_MIN_SIMILARITY = 0.12
TRANSIENT_HOST_MIN_MARGIN = 0.055


def set_cancellation_token(token):
    global _CANCELLATION_TOKEN
    _CANCELLATION_TOKEN = token


def verify_pipeline_contract(legacy, launcher_path, launcher_build_id):
    """确保入口与两个核心模块来自同一目录、同一构建版本。"""
    frozen = bool(getattr(sys, "frozen", False))
    expected_root = os.path.normcase(
        os.path.realpath(os.path.dirname(os.path.abspath(launcher_path)))
    )
    entries = (
        ("auto_asr", launcher_path, launcher_build_id),
        ("subtitle_core", getattr(legacy, "__file__", ""), getattr(legacy, "PIPELINE_BUILD_ID", "")),
        ("moss_firered_pipeline", __file__, PIPELINE_BUILD_ID),
    )
    normalized = []
    problems = []
    for name, path, build_id in entries:
        resolved = os.path.realpath(os.path.abspath(path)) if path else ""
        root = os.path.normcase(os.path.dirname(resolved)) if resolved else ""
        normalized.append((name, resolved, str(build_id or "")))
        if not resolved:
            problems.append(f"{name} 路径无效：{resolved or '<missing>'}")
        elif not frozen and not os.path.isfile(resolved):
            problems.append(f"{name} 路径无效：{resolved}")
        elif not frozen and root != expected_root:
            problems.append(f"{name} 不在入口目录：{resolved}")

    build_ids = {build_id for _, _, build_id in normalized if build_id}
    if len(build_ids) != 1 or any(not build_id for _, _, build_id in normalized):
        detail = "；".join(f"{name}={build_id or '<missing>'}" for name, _, build_id in normalized)
        problems.append(f"构建版本不一致：{detail}")
    if problems:
        raise RuntimeError("流水线文件自检失败：\n- " + "\n- ".join(problems))

    print(f"[流水线版本] {normalized[0][2]}")
    for name, path, _ in normalized:
        print(f"   {name}: {path}")
    return {
        "build_id": normalized[0][2],
        "paths": {name: path for name, path, _ in normalized},
    }


def _script_paths(legacy):
    script_dir = legacy.SCRIPT_DIR

    def _models_root():
        # P8C-R3.1: models live under the registered MODEL_ROOT (persisted,
        # independent of the install directory). dist-relative models/ stays
        # as fallback for installs that really ship their own model tree.
        try:
            from twobyteasr.runtime_paths import get_runtime_paths

            root = str(get_runtime_paths().model_root)
            if root and os.path.isdir(root):
                return root
        except Exception:
            pass
        return os.path.join(script_dir, "models")

    def role_python(role):
        # RuntimeEnvironmentRegistry: registered/legacy venvs, never a venv
        # expected inside the packaged install directory. When nothing is
        # found the stable root is reported so repair targets one location.
        try:
            from twobyteasr.system.runtime_registry import (
                intended_runtime_root,
                resolve_runtime_python,
            )

            resolved = resolve_runtime_python(role)
            if resolved:
                return resolved
            return os.path.join(intended_runtime_root(role), "Scripts", "python.exe")
        except Exception:
            venv = ".venv-" + role.replace("_", "-")
            return os.path.join(script_dir, venv, "Scripts", "python.exe")

    models = _models_root()
    frozen = bool(getattr(sys, "frozen", False))
    # Packaged runs use the workers/ copy of moss_worker.py: it sits in a
    # pyd-free subdirectory so the isolated (-I) 3.12 venv never resolves
    # the GUI bundle's cp310 extensions from the install root.
    moss_worker_path = os.path.join(script_dir, "moss_worker.py")
    if frozen:
        workers_copy = os.path.join(script_dir, "workers", "moss_worker.py")
        if os.path.isfile(workers_copy):
            moss_worker_path = workers_copy
    return {
        "main_python": role_python("main"),
        "moss_python": role_python("moss"),
        "moss_worker": moss_worker_path,
        "firered_llm_worker": os.path.join(script_dir, "firered_llm_worker.py"),
        "firered_llm_python": role_python("firered_llm"),
        "firered_vad": os.path.join(models, "FireRedVAD", "VAD"),
        "firered_source": os.path.join(script_dir, "third_party", "FireRedASR2S"),
        "firered_worker": os.path.join(script_dir, "firered_aed_worker.py"),
        "qwen_worker": os.path.join(script_dir, "qwen_asr_worker.py"),
        "qwen_aligner_worker": os.path.join(script_dir, "qwen_aligner_worker.py"),
        "firered_llm": os.path.join(models, "FireRedASR2-LLM"),  # 可选本地复核；不在 dependencies.lock.json，需手动放置模型
        "speaker_embedding": os.path.join(models, "spkrec-ecapa-voxceleb"),
    }


def _grouping_prompt_signature(uses_ai):
    """The AI line-breaking prompt in the grouped cache key (2026-10-18).

    Left out for the unchanged built-in Chinese prompt, so existing Chinese
    caches stay valid; the revised Japanese prompt and any user guidance
    (settings ``grouping_prompts``) make a new key.
    """
    from twobyteasr.subtitle_rules.grouping_request import (
        GROUPING_PROMPT_VERSION, grouping_prompt_key, task_prompt_language)
    key = grouping_prompt_key(task_prompt_language()) if uses_ai else GROUPING_PROMPT_VERSION
    return {} if key == GROUPING_PROMPT_VERSION else {"grouping_prompt": key}


def _path_signature(path):
    if not os.path.exists(path):
        return {"path": os.path.normcase(os.path.abspath(path)), "missing": True}
    if os.path.isfile(path):
        stat = os.stat(path)
        return {"path": os.path.normcase(os.path.abspath(path)), "size": stat.st_size, "mtime": stat.st_mtime_ns}
    newest = 0
    count = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                stat = os.stat(os.path.join(root, name))
            except OSError:
                continue
            count += 1
            newest = max(newest, stat.st_mtime_ns)
    return {"path": os.path.normcase(os.path.abspath(path)), "files": count, "mtime": newest}


def _model_result_count(value):
    """Count concrete model output without treating an empty fallback as success."""
    if isinstance(value, dict) and value.get("result_type") == "ASRResult":
        rows = value.get("segments")
        return len(rows) if isinstance(rows, list) else 0
    if isinstance(value, dict):
        for key in ("segments", "tokens", "chunks", "references"):
            rows = value.get(key)
            if isinstance(rows, (list, tuple)):
                return sum(1 for row in rows if _model_row_is_valid(row))
        return 0
    if isinstance(value, (list, tuple)):
        return sum(1 for row in value if _model_row_is_valid(row))
    return 0


def _model_row_is_valid(row):
    if isinstance(row, dict):
        text = str(row.get("text") or row.get("content") or "").strip()
        if text:
            return True
        timestamps = row.get("timestamp") or row.get("tokens")
        return isinstance(timestamps, (list, tuple)) and bool(timestamps)
    return bool(str(row or "").strip())


def _model_stage_summary(legacy):
    """Collapse auditable model transitions into a persisted per-model view."""
    report_api = getattr(getattr(legacy, "task_reporting", None), "active_media_report", None)
    report = report_api() if callable(report_api) else None
    events = list(report.get("events", [])) if isinstance(report, dict) else []
    from twobyteasr.recognition.model_execution import summarize_model_events
    return summarize_model_events(events)


def _timing_owners(segments):
    """Report the owners actually attached to the assembled segments."""
    counts = {}
    for segment in segments:
        owner = str(getattr(segment, 'final_timing_owner', '') or 'unknown')
        counts[owner] = counts.get(owner, 0) + 1
    counts = dict(sorted(counts.items()))
    return (' + '.join(counts) if counts else 'unknown'), counts


def _record_fused_review_classification(
    legacy, segments, *, firered_selected, firered_failed, qwen_selected, qwen_failed
):
    """Classify fused evidence after all selected stages have settled."""
    from twobyteasr.recognition.asr_source_evidence import _confidence
    counts = {
        "MULTI_SOURCE_AGREEMENT": 0,
        "MULTI_SOURCE_CONFLICT": 0,
        "SINGLE_SOURCE_DEGRADED": 0,
        "TIMING_LOW_CONFIDENCE": 0,
        "TEXT_LOW_CONFIDENCE": 0,
        "TEXT_CONFIDENCE_UNKNOWN": 0,
    }
    for segment in segments:
        has_firered = bool(segment.firered_text)
        has_qwen = bool(segment.qwen_text)
        independent = has_firered and has_qwen
        if independent and (getattr(segment, 'caption_arbitration', None) or {}).get('source_models'):
            from twobyteasr.recognition.review_decision import evidence_families, writer_family
            families = {writer_family(segment), *evidence_families(segment)}
            independent = len(families) == 3 and None not in families
        if independent:
            similarity = legacy.asr_consensus_similarity(
                segment.firered_text, segment.qwen_text
            )
            counts[
                "MULTI_SOURCE_AGREEMENT"
                if similarity >= legacy.ASR_CONSENSUS_MIN_SIMILARITY
                else "MULTI_SOURCE_CONFLICT"
            ] += 1
        elif (firered_selected and firered_failed) or (qwen_selected and qwen_failed):
            counts["SINGLE_SOURCE_DEGRADED"] += 1
        aligned = float((getattr(segment, "caption_arbitration", None) or {})
                        .get("forced_alignment_window", {}).get("token_count", 0) or 0) > 0
        if firered_selected and not aligned and (
            firered_failed
            or not has_firered
            or float(segment.firered_alignment_confidence or 0.0) < 0.60
        ):
            counts["TIMING_LOW_CONFIDENCE"] += 1
        qwen_score = _confidence({"qwen_confidence": segment.qwen_confidence,
            "qwen_confidence_available": getattr(segment, "qwen_confidence_available", False)}, "qwen3-asr")
        if qwen_selected and qwen_score is None:
            counts["TEXT_CONFIDENCE_UNKNOWN"] += 1
        if qwen_selected and qwen_score is not None and qwen_score < 0.60:
            counts["TEXT_LOW_CONFIDENCE"] += 1
    legacy.record_run_event(
        "review_classification",
        phase="post_model_fusion",
        unit='source_segment', non_exclusive_dimensions=True,
        missing_reference_is_not_text_error=True,
        counts=counts,
        segment_count=len(segments),
    )
    return counts


def _real_three_source_cue_evidence(segments, *, limit=5):
    """Persist bounded rows proving that all three real ASR sources were joined.

    The row keeps each recognizer's own text and timing contract.  It is only
    emitted when MOSS text, a FireRed token window, and Qwen text are all
    present; disagreement is retained for review rather than hidden by the
    final text owner.
    """
    rows = []
    for segment in segments:
        if not (
            segment.moss_text
            and segment.firered_text
            and segment.firered_end > segment.firered_start
            and segment.qwen_text
        ):
            continue
        if (getattr(segment, 'caption_arbitration', None) or {}).get('source_models'):
            from twobyteasr.recognition.review_decision import evidence_families, writer_family
            if writer_family(segment) != 'moss' or evidence_families(segment) != ('firered', 'qwen3_asr'):
                continue
        rows.append(
            {
                "cue_id": int(segment.segment_id),
                "moss": {
                    "text": str(segment.moss_text),
                    "start": round(float(segment.moss_start), 3),
                    "end": round(float(segment.moss_end), 3),
                },
                "firered": {
                    "text": str(segment.firered_text),
                    "start": round(float(segment.firered_start), 3),
                    "end": round(float(segment.firered_end), 3),
                    "confidence": round(float(segment.firered_alignment_confidence or 0.0), 3),
                },
                "qwen": {
                    "text": str(segment.qwen_text),
                    "confidence": round(float(segment.qwen_confidence or 0.0), 3),
                },
                "final": {
                    "text": str(segment.final_text or segment.text),
                    "start": round(float(segment.final_start or segment.start), 3),
                    "end": round(float(segment.final_end or segment.end), 3),
                    "text_owner": str(segment.final_text_owner or "MOSS"),
                    "timing_owner": str(segment.final_timing_owner or "MOSS"),
                },
                "text_similarity": round(
                    float(segment.reference_consensus or 0.0), 3
                ),
            }
        )
        if len(rows) >= max(1, int(limit)):
            break
    return rows


def _model_event(
    legacy,
    event,
    *,
    model_id,
    role,
    backend,
    media_path,
    worker,
    runtime,
    started_at=None,
    ended_at=None,
    segment_count=0,
    failure_reason="",
    ready=None,
    missing_paths=(),
    execution="runtime",
    telemetry=None,
):
    """Emit an auditable model state transition with no secret-bearing fields."""
    now = time.time()
    start = float(started_at if started_at is not None else now)
    end = float(ended_at if ended_at is not None else now)
    payload = dict(
        model_id=str(model_id),
        role=str(role),
        backend=str(backend),
        worker=str(worker or ""),
        runtime=str(runtime or ""),
        input=str(media_path or ""),
        started_at_ms=round(start * 1000.0, 3),
        ended_at_ms=round(end * 1000.0, 3),
        elapsed_seconds=round(max(0.0, end - start), 3),
        segment_count=int(segment_count or 0),
        failure_reason=str(failure_reason or ""),
        environment_ready=ready,
        missing_paths=[str(path) for path in missing_paths],
        execution=str(execution or "runtime"),
        thread=threading.current_thread().name,
    )
    if isinstance(telemetry, dict):
        payload.update({str(key): value for key, value in telemetry.items()})
    legacy.record_run_event(
        event,
        **payload,
    )


def _run_audited_model_stage(
    legacy,
    *,
    model_id,
    role,
    backend,
    media_path,
    worker,
    runtime,
    runner,
    selected=True,
    allow_failure=False,
    skip_reason="",
    environment_probe=None,
    preserve_empty=False,
):
    """Run one selected ASR stage and make empty/failure states explicit."""
    if not selected:
        _model_event(
            legacy,
            "MODEL_SKIPPED",
            model_id=model_id,
            role=role,
            backend=backend,
            media_path=media_path,
            worker=worker,
            runtime=runtime,
            failure_reason=skip_reason or "not_selected",
            execution="skipped",
        )
        return []

    _model_event(
        legacy,
        "MODEL_SELECTED",
        model_id=model_id,
        role=role,
        backend=backend,
        media_path=media_path,
        worker=worker,
        runtime=runtime,
        ready=None,
    )

    missing = [
        path for path in (worker, runtime)
        if path and not os.path.exists(path)
    ]
    if not callable(environment_probe):
        _model_event(
            legacy,
            "MODEL_ENVIRONMENT_READY",
            model_id=model_id,
            role=role,
            backend=backend,
            media_path=media_path,
            worker=worker,
            runtime=runtime,
            ready=not missing,
            missing_paths=missing,
        )
    if missing:
        reason = "environment_missing:" + ",".join(str(path) for path in missing)
        if callable(environment_probe):
            _model_event(
                legacy,
                "MODEL_ENVIRONMENT_READY",
                model_id=model_id,
                role=role,
                backend=backend,
                media_path=media_path,
                worker=worker,
                runtime=runtime,
                ready=False,
                missing_paths=missing,
                failure_reason=reason,
            )
        _model_event(
            legacy,
            "MODEL_FAILED",
            model_id=model_id,
            role=role,
            backend=backend,
            media_path=media_path,
            worker=worker,
            runtime=runtime,
            segment_count=0,
            failure_reason=reason,
        )
        if allow_failure:
            return []
        raise RuntimeError(f"{model_id} environment is not ready: {reason}")
    telemetry = {}
    if callable(environment_probe):
        try:
            telemetry = dict(environment_probe() or {})
        except BaseException as exc:
            telemetry = {"probe_error": f"{type(exc).__name__}: {exc}"}
        ready = bool(telemetry.get("ready"))
        _model_event(
            legacy,
            "MODEL_ENVIRONMENT_READY",
            model_id=model_id,
            role=role,
            backend=backend,
            media_path=media_path,
            worker=worker,
            runtime=runtime,
            ready=ready,
            failure_reason=str(telemetry.get("error") or "") if not ready else "",
            telemetry=telemetry,
        )
        if not ready:
            reason = "environment_not_ready:" + str(telemetry.get("error") or "probe_failed")
            _model_event(
                legacy,
                "MODEL_FAILED",
                model_id=model_id,
                role=role,
                backend=backend,
                media_path=media_path,
                worker=worker,
                runtime=runtime,
                segment_count=0,
                failure_reason=reason,
                telemetry=telemetry,
            )
            if allow_failure:
                return []
            raise RuntimeError(f"{model_id} environment is not ready: {reason}")
    started = time.time()
    _model_event(
        legacy,
        "MODEL_STAGE_ENTERED",
        model_id=model_id,
        role=role,
        backend=backend,
        media_path=media_path,
        worker=worker,
        runtime=runtime,
        started_at=started,
        execution="stage_entered_not_worker_start",
    )
    try:
        value = runner()
    except BaseException as exc:
        if isinstance(exc, (KeyboardInterrupt, SystemExit, CancelledError)):
            raise
        ended = time.time()
        _model_event(
            legacy,
            "MODEL_FAILED",
            model_id=model_id,
            role=role,
            backend=backend,
            media_path=media_path,
            worker=worker,
            runtime=runtime,
            started_at=started,
            ended_at=ended,
            failure_reason=f"{type(exc).__name__}: {exc}",
            telemetry=telemetry,
        )
        if allow_failure:
            return []
        raise
    legacy.record_run_event(
        "MODEL_RESULT_SCHEMA",
        model_id=model_id,
        producer=f"{model_id}_runner",
        consumer="model_audit",
        shape=schema_shape(value),
    )
    count = _model_result_count(value)
    ended = time.time()
    gap_complete=(model_id=='firered' and isinstance(value,dict) and
                  (value.get('metadata') or {}).get('review_scope')=='gap_only' and
                  (value.get('metadata') or {}).get('worker_completed'))
    no_speech=(model_id=='firered' and isinstance(value,dict) and value.get('metadata',{}).get('no_speech_windows'))
    if count <= 0 and not gap_complete and not no_speech:
        reason = "empty_result"
        _model_event(
            legacy,
            "MODEL_FAILED",
            model_id=model_id,
            role=role,
            backend=backend,
            media_path=media_path,
            worker=worker,
            runtime=runtime,
            started_at=started,
            ended_at=ended,
            segment_count=0,
            failure_reason=reason,
            telemetry=telemetry,
        )
        if allow_failure:
            return value if preserve_empty else []
        raise RuntimeError(f"{model_id} returned no usable segments")
    _model_event(
        legacy,
        "MODEL_COMPLETED",
        model_id=model_id,
        role=role,
        backend=backend,
        media_path=media_path,
        worker=worker,
        runtime=runtime,
        started_at=started,
        ended_at=ended,
        segment_count=count,
        telemetry=telemetry,
    )
    return value


def check_runtime(legacy):
    legacy.check_runtime()
    from twobyteasr.recognition.asr import check_selected_worker_dependencies
    check_selected_worker_dependencies(legacy)
    from twobyteasr.system.hardware import (
        require_cuda_runtime,
        require_local_torch_runtime,
        selected_cuda_components,
    )
    from twobyteasr.model_integrity import verify_model_files
    from importlib.metadata import PackageNotFoundError, version as package_version

    require_local_torch_runtime(legacy.RUNTIME_SETTINGS)
    cuda_components = selected_cuda_components(legacy.RUNTIME_SETTINGS)
    if cuda_components:
        require_cuda_runtime(cuda_components)
    primary_key = str(getattr(legacy, "PRIMARY_ASR_BACKEND", "moss"))
    if legacy.FIRERED_ASR_BACKEND == 'haas_native' and primary_key != 'haas_ja':
        raise ValueError('Haas 原生時間只適用於 Haas-ja-v1.0 主力轉寫。')
    if primary_key in {'vibevoice_1_5b', 'vibevoice_7b'}:
        raise RuntimeError('VibeVoice-ASR-Streaming 已移除，请在模型工坊选择现有主力模型。')
    if primary_key == "none":
        raise RuntimeError("尚未选择主力转写模型。请先在模型工坊选择一个主力模型。")
    if primary_key == "moss" and not getattr(sys, "frozen", False):
        # Source mode still computes ECAPA chunk stitching in this queue
        # interpreter; unlike Qwen, this is a genuine in-process dependency.
        try:
            package_version("speechbrain")
        except PackageNotFoundError as exc:
            raise RuntimeError(
                f"主程序运行环境（{sys.executable}）缺少说话人分块拼接依赖 speechbrain。"
                "请运行 setup_environment.bat 或 repair_environment.bat 安装主环境完整契约。"
            ) from exc
    paths = _script_paths(legacy)
    required = []
    if primary_key == "moss":
        required.extend(
            [
                (paths["firered_vad"], "FireRedVAD 模型"),
                (paths["moss_python"], "MOSS 独立 Python 环境"),
                (paths["moss_worker"], "MOSS 子进程桥接脚本"),
                (paths["speaker_embedding"], "ECAPA 说话人嵌入模型"),
            ]
        )
    elif primary_key == "firered":
        required.extend(
            [(legacy.FIRERED_SOURCE_DIR, "FireRedASR2S 源码"), (legacy.FIRERED_MODEL_DIR, "FireRedASR2-AED 模型")]
        )
    elif primary_key == "qwen_local":
        required.append((legacy.resolve_qwen_asr_local_source(), "Qwen3-ASR 主力模型"))
    elif primary_key == "firered_llm":
        required.extend(
            [
                (paths["firered_llm"], "FireRedASR2-LLM 模型"),
                (paths["firered_llm_python"], "FireRed LLM 独立 Python 环境"),
                (paths["firered_llm_worker"], "FireRed LLM 子进程 Adapter"),
            ]
        )
    elif primary_key == "whisper_turbo":
        required.append((legacy.resolve_whisper_local_source(), "Whisper Turbo 主力模型"))
    elif primary_key in {"sensevoice", "funasr_nano", "paraformer"}:
        required.append((legacy.resolve_funasr_local_source(primary_key), f"{primary_key} 主力模型"))
    elif primary_key in {"mlx_qwen3_asr", "mlx_qwen3_asr_1_7b"}:
        from twobyteasr.recognition.mlx_backend import asr_key, model_dir as mlx_model_dir
        key = asr_key(primary_key)
        required.append((str(mlx_model_dir(key) or f"MLX {key}（未安装）"), "MLX Qwen3-ASR 主力模型"))
    if legacy.FIRERED_ASR_BACKEND == "local":
        required.extend(
            [
                (legacy.FIRERED_SOURCE_DIR, "FireRedASR2S 源码"),
                (legacy.FIRERED_MODEL_DIR, "FireRedASR2-AED 模型"),
            ]
        )
    elif legacy.FIRERED_ASR_BACKEND == "mlx_qwen_aligner":
        from twobyteasr.recognition.mlx_backend import ALIGNER_KEY, model_dir as mlx_model_dir
        required.append((str(mlx_model_dir(ALIGNER_KEY) or "MLX Qwen3-ForcedAligner（未安装）"), "MLX Qwen3 ForcedAligner 模型"))
    elif legacy.FIRERED_ASR_BACKEND == "mfa_aligner":
        from twobyteasr.recognition import mfa_aligner as _mfa
        required.append((str(_mfa.runtime_python() or "MFA 运行环境（未安装）"), "MFA 运行环境"))
        required.append((str(_mfa.model_dir("Chinese") or "MFA 中文模型（未安装）"), "MFA 中文模型"))
        required.append((str(_mfa.model_dir("Japanese") or "MFA 日语模型（未安装）"), "MFA 日语模型"))
    elif legacy.FIRERED_ASR_BACKEND == "whisper_turbo":
        required.append((legacy.resolve_whisper_local_source(), "Whisper 字幕时间轴模型"))
    elif legacy.FIRERED_ASR_BACKEND == "paraformer":
        required.append((legacy.resolve_funasr_local_source("paraformer"), "Paraformer 模型"))

    review_key = str(legacy.QWEN_ASR_BACKEND)
    if review_key == "local":
        required.append((legacy.resolve_qwen_asr_local_source(), "Qwen3-ASR 复核模型"))
    elif review_key == "firered":
        required.extend(((legacy.FIRERED_SOURCE_DIR, "FireRedASR2S 源码"),
                         (legacy.FIRERED_MODEL_DIR, "FireRedASR2-AED 文字复核模型")))
    elif review_key == "firered_llm":
        required.extend(
            [
                (paths["firered_llm"], "FireRedASR2-LLM 复核模型"),
                (paths["firered_llm_python"], "FireRed LLM 独立 Python 环境"),
                (paths["firered_llm_worker"], "FireRed LLM 子进程 Adapter"),
            ]
        )
    elif review_key == "whisper_turbo":
        required.append((legacy.resolve_whisper_local_source(), "Whisper Turbo 复核模型"))
    elif review_key in {"sensevoice", "funasr_nano"}:
        required.append((legacy.resolve_funasr_local_source(review_key), f"{review_key} 复核模型"))
    # 2026-12-08: Cohere Transcribe 2 (primary, review or timeline): its own runtime
    # and model folder. The worker checks the locked file hashes when it loads.
    from twobyteasr.recognition import cohere_backend as _cohere
    for _key, _use in ((primary_key, "主力模型"), (review_key, "复核模型"),
                       (_cohere.ALIGNERS.get(str(legacy.FIRERED_ASR_BACKEND), ""), "字幕时间轴模型")):
        if _key in _cohere.BACKENDS:
            required.append((str(_cohere.runtime_python() or "Cohere 运行环境（未安装）"), "Cohere Transcribe 2 独立运行环境"))
            required.append((str(_cohere.model_dir(_key) or f"{_cohere.LABELS[_key]}（未安装）"), f"{_cohere.LABELS[_key]} {_use}"))
    missing = []
    for path, label in required:
        if not os.path.exists(path):
            entry = f"{label}（{os.path.normcase(os.path.abspath(path))}）"
            if entry not in missing:  # one runtime serving two roles is named once
                missing.append(entry)
    if missing:
        raise RuntimeError(
            "缺少新流水线组件：" + "、".join(missing)
            + "。\n请在模型工坊准备对应的模型或运行环境。"
        )
    if primary_key == "moss":
        from twobyteasr.runtime_paths import resolve_model_dir

        verify_model_files("moss", resolve_model_dir("MOSS-Transcribe-Diarize"))
        verify_model_files("speaker_embedding", paths["speaker_embedding"])
    elif primary_key == "firered":
        verify_model_files("firered_aed", legacy.FIRERED_MODEL_DIR)
    elif primary_key == "qwen_local":
        verify_model_files("qwen_asr", legacy.resolve_qwen_asr_local_source())
    elif primary_key == "firered_llm":
        verify_model_files("firered_llm", paths["firered_llm"])
    elif primary_key == "whisper_turbo":
        verify_model_files("whisper_turbo", legacy.resolve_whisper_local_source())
    elif primary_key == "haas_ja":
        from twobyteasr.recognition.haas_backend import bundle, configuration
        bundle(configuration(get_runtime_context().asr_settings_snapshot or legacy.RUNTIME_SETTINGS))
    elif primary_key in {"sensevoice", "funasr_nano", "paraformer"}:
        verify_model_files(primary_key, legacy.resolve_funasr_local_source(primary_key))
    if primary_key == "moss":
        from twobyteasr.runtime_paths import resolve_model_dir

        verify_model_files("firered_vad", resolve_model_dir("FireRedVAD"))
    if legacy.FIRERED_ASR_BACKEND == "local":
        from twobyteasr.model_integrity import verify_aed_for_queue
        verify_aed_for_queue(legacy.FIRERED_MODEL_DIR)
    elif legacy.FIRERED_ASR_BACKEND in {"qwen_aligner", "qwen_ultra_aligner", "qwen_ultra_head"}:
        from twobyteasr.local_models.alignment_readiness import qwen_status
        aligner_backend = legacy.selected_qwen_aligner_backend()
        state = qwen_status(aligner_backend, verify=True, directory=legacy.resolve_qwen_aligner_local_source())
        legacy.record_run_event('alignment_preflight', **state)
        if not state['ready']:
            raise RuntimeError(f"[alignment:{state['state']}] 字幕时间轴 {state['label']}："
                               f"{state['reason']}。请打开模型工坊，准备或验证对应的对齐模型。")
    elif legacy.FIRERED_ASR_BACKEND == "whisper_turbo":
        verify_model_files("whisper_turbo", legacy.resolve_whisper_local_source())
    elif legacy.FIRERED_ASR_BACKEND == "paraformer":
        verify_model_files("paraformer", legacy.resolve_funasr_local_source("paraformer"))
    if review_key == "local":
        verify_model_files("qwen_asr", legacy.resolve_qwen_asr_local_source())
    elif review_key == "firered":
        verify_model_files("firered_aed", legacy.FIRERED_MODEL_DIR)
    elif review_key == "firered_llm":
        verify_model_files("firered_llm", paths["firered_llm"])
    elif review_key == "whisper_turbo":
        verify_model_files("whisper_turbo", legacy.resolve_whisper_local_source())
    elif review_key in {"sensevoice", "funasr_nano"}:
        verify_model_files(review_key, legacy.resolve_funasr_local_source(review_key))
    status = getattr(legacy, "host_voiceprint_status_summary", None)
    if callable(status):
        print(f"   [主播声纹] {status()}")
    _preflight_cloud_stages(legacy)


# All operations in this check validate configuration or readiness. Model execution
# remains downstream of both this check and the managed interpreter gate.
check_runtime.parallel_preflight = True


def _preflight_cloud_stages(legacy):
    """开跑前（t=0）校验云端校对/断句配置，杜绝 30 分钟后才失败。

    2026-09-03 run eca757：grok_account（Grok 登陆）用户在阶段 8 才发现
    校对无 API 密钥，30 分钟 GPU 转写整轮作废。HTTP 端点缺模型/地址/密钥、
    CLI 传输未安装/未登录都必须在这里立即抛错，错误信息给出可行动指引。
    """
    context = get_runtime_context()
    if context.recognition_purpose == 'analysis':
        legacy.record_run_event('cloud_preflight_skipped', reason='analysis_has_no_cloud_text_stages')
        return
    from twobyteasr.providers.ai_providers import provider_for_stage
    from twobyteasr.providers.llm_config import validate_endpoint
    from twobyteasr.providers.asr_provider_snapshot import task_provider_snapshot
    task_settings = context.asr_settings_snapshot or legacy.RUNTIME_SETTINGS
    from twobyteasr.recognition.text_ai_plan import text_ai_plan
    plan = text_ai_plan(task_settings, purpose=context.recognition_purpose)
    stages = [(stage, {"polish": "字幕校对模型", "group": "全文断句模型"}[stage]) for stage in plan.roles]
    for stage in ('polish', 'group'):
        if stage not in plan.roles:
            legacy.record_run_event('text_ai_stage_disabled', stage=stage, reason='user_disabled')
    for stage, label in stages:
        snapshot = task_provider_snapshot(stage)
        endpoint = snapshot.endpoint()
        transport = snapshot.transport
        legacy.record_run_event("asr_provider_snapshot", job_id=context.job_id,
                                stage=f"preflight_{stage}", **snapshot.public_identity())
        if snapshot.kind == "cli":
            # CLI 传输的模型名来自 provider profile（可为空=CLI 默认模型），
            # 没有 API 密钥概念；只校验会话可用性。
            provider = provider_for_stage(snapshot.execution_settings(), stage)
            probe = provider.validate(use_cache=True)
            if not probe.available or not probe.authenticated:
                raise RuntimeError(
                    f"{label}使用账号登陆传输（{getattr(transport, 'value', transport)}），"
                    f"当前不可用：{probe.message}。"
                    "请在 AI 模型与密钥中完成登录，或改选 DeepSeek 等 OpenAI 兼容厂商并填写 API 密钥。"
                )
            model_hint = str(endpoint.get("model", "")).strip() or "CLI 默认模型"
            print(f"   [云端预检] {label}：账号会话可用（{model_hint}）。")
        else:
            validate_endpoint(endpoint, label)
            print(
                f"   [云端预检] {label}：{endpoint.get('provider', 'custom')} "
                f"端点配置有效。"
            )


def _cancel_requested():
    if _CANCELLATION_TOKEN is not None and _CANCELLATION_TOKEN.is_cancelled:
        return True
    if os.name != "nt" or not sys.stdin or not sys.stdin.isatty():
        return False
    try:
        import msvcrt

        if msvcrt.kbhit():
            return msvcrt.getwch().lower() == "q"
    except (ImportError, OSError):
        pass
    return False


def _parallel_cancel_poll():
    """并行编排层在安全点抛出取消：队列令牌或控制台 Q 键。"""
    if _cancel_requested():
        raise CancelledError("任务已取消。")


def _run_streaming_worker(
    command,
    timeout_seconds,
    no_progress_seconds=MOSS_NO_PROGRESS_TIMEOUT_SECONDS,
    *,
    abort_event=None,
    line_prefix="",
):
    # 所有走本函数的 worker 都以 `-I`（隔离模式）启动：隔离模式隐含 -E、
    # 无视 PYTHON* 环境变量，ACP=936 的机器上子进程会把中文进度按 GBK 写进
    # 管道（2026-09-20 运行日志乱码实录）。-X utf8 是显式解释器选项，在
    # -I 下依然生效，因此在这里统一钉住子进程 stdio 编码。
    command = python_utf8_command(command)
    worker_owner = get_runtime_context()
    worker_job_id = str(getattr(worker_owner, 'job_id', '') or '')
    # Python 3.12 子进程的 stdout 接到 PIPE 后会回落到 Windows 本地代码页；
    # 主进程按 UTF-8 解码时就会把中文进度替换成问号/�。注意 -I 会忽略全部
    # PYTHON* 环境变量（隐含 -E），因此必须用 -X utf8 这个显式解释器选项
    # 固定子进程 stdio 编码，环境变量只对无 -I 的子进程有意义。
    # P8C-R3.1: 剥离冻结宿主遗留的 PYTHONHOME/PYTHONPATH/_MEIPASS2，
    # 否则外部 venv python 无法启动（No module named 'encodings'）。
    worker_env = utf8_worker_environment()
    # P8C-R3.1: 子进程 CWD 绝不能是打包安装根——dist 根带有 GUI 的 cp310
    # .pyd，外部 venv python 的 sys.path[0]=''（CWD 搜索）会加载到它们并报
    # "Module use of python310.dll conflicts"。用解释器自己的 Scripts 目录。
    worker_cwd = os.path.dirname(str(command[0] if not isinstance(command[0], Path) else Path(command[0]))) or None
    if getattr(sys, "frozen", False):
        # 打包宿主的 PATH 含 bundle 目录（python3.dll/python310.dll 所在），
        # 外部 venv python 的 CWD/PATH 搜索会加载它们并报
        # "Module use of python310.dll conflicts"。worker 需要 venv 自身、
        # Windows 系统目录和 tools/ffmpeg（media_duration 用 ffprobe）。
        venv_scripts = os.path.dirname(str(command[0]))
        system_root = worker_env.get("SystemRoot") or r"C:\Windows"
        try:
            from twobyteasr.runtime_paths import detect_install_root

            install_root = detect_install_root()
        except Exception:
            install_root = os.path.dirname(venv_scripts)
        ffmpeg_bin = os.path.join(install_root, "tools", "ffmpeg", "bin")
        worker_env["PATH"] = os.pathsep.join(
            [
                venv_scripts,
                ffmpeg_bin,
                os.path.join(system_root, "System32"),
                system_root,
                os.path.join(system_root, "System32", "Wbem"),
                os.path.join(system_root, "System32", "WindowsPowerShell", "v1.0"),
            ]
        )
    if any(Path(str(arg)).name == "moss_worker.py" for arg in command):
        from twobyteasr.recognition.resident_worker import open_request
        def check_admission():
            if get_runtime_context() is not worker_owner or _cancel_requested():
                raise CancelledError("MOSS 任务已取消或被替换。")
            if abort_event is not None and abort_event.is_set():
                raise RuntimeError("同组 MOSS 工作进程已停止。")
        process = open_request(command,environment=worker_env,cwd=worker_cwd,merged=True,check=check_admission)
    else:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=worker_env,
            cwd=worker_cwd,
            **hidden_subprocess_kwargs(),
        )
    from twobyteasr.recognition.cache import record_run_event
    worker_identity = dict(model_id='moss', backend='moss', pid=process.pid,
        job_id=worker_job_id,
        worker=next((str(arg) for arg in command if str(arg).endswith('moss_worker.py')), ''), runtime=str(command[0]),
        role='primary_transcription', execution='worker_process_started', loaded=None)
    record_run_event('asr_worker_started', **worker_identity)
    record_run_event('MODEL_STARTED', **worker_identity)
    if sys.stdin and sys.stdin.isatty():
        print("      MOSS 运行中可按 Q 安全取消本次任务。", flush=True)
    output_queue = queue.Queue()

    def read_output():
        try:
            for line in process.stdout:
                output_queue.put(line.rstrip())
        finally:
            output_queue.put(None)

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    lines = []
    finished_output = False
    started = time.monotonic()
    last_output = started
    try:
        while process.poll() is None or not finished_output:
            if get_runtime_context() is not worker_owner:
                raise CancelledError('MOSS旧任务已被替换，停止worker并拒绝迟到结果。')
            now = time.monotonic()
            if now - started > timeout_seconds:
                raise TimeoutError(f"MOSS 子进程超过 {timeout_seconds / 60:.0f} 分钟未完成。")
            if process.poll() is None and now - last_output > no_progress_seconds:
                raise TimeoutError(
                    f"MOSS 连续 {no_progress_seconds / 60:.0f} 分钟没有任何进度输出，"
                    "已停止疑似卡死进程；整段任务未完成，诊断已保留。"
                )
            if _cancel_requested():
                raise KeyboardInterrupt("用户按 Q 取消 MOSS。")
            if abort_event is not None and abort_event.is_set():
                raise RuntimeError("同组 MOSS 工作进程失败，已停止当前进程。")
            try:
                line = output_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if line is None:
                finished_output = True
                continue
            progress = None
            if line.startswith("MOSS_EVENT "):
                try:
                    progress = json.loads(line[len("MOSS_EVENT "):])
                    record_run_event("asr_worker_progress", backend="moss", job_id=worker_job_id, **progress)
                except (ValueError, TypeError):
                    pass
            if not progress or not progress.get("heartbeat"):
                last_output = time.monotonic()
            if line:
                lines.append(line)
                print(f"      MOSS{line_prefix}: {line}", flush=True)
        reader.join(timeout=2.0)
        return process.returncode, lines
    except BaseException as exc:
        exc.output_lines = list(lines)
        stop_process_tree(process)
        reader.join(timeout=2.0)
        raise
    finally:
        if process.poll() is None:
            stop_process_tree(process)
        record_run_event('asr_worker_exited', model_id='moss', backend='moss',
            job_id=worker_job_id, pid=process.pid, returncode=process.poll(), readers_stopped=not reader.is_alive())


def _chunk_moss_audio(shared_audio, temp_dir, legacy):
    """Compatibility name: transport ONE complete task PCM, never slice it."""
    from twobyteasr.recognition.worker_pcm import mapped_source
    path, offset = mapped_source(shared_audio)
    if path is None:
        path = os.path.join(temp_dir, "moss_full_audio.npy")
        np.save(path, np.asarray(shared_audio, dtype="<f4"), allow_pickle=False)
    return [{"chunk_id": 1, "audio": path, "offset": 0.0,
             "duration": len(shared_audio) / legacy.AUDIO_SAMPLE_RATE,
             "sample_count": len(shared_audio), "sample_offset": offset, "sample_rate": legacy.AUDIO_SAMPLE_RATE}]


def _moss_parallel_worker_count(jobs, legacy, total_vram_gb=None, free_vram_gb=None):
    # Persisted legacy settings cannot reactivate independent MOSS contexts.
    return 1


def _moss_worker_failure(output_path, returncode, output_lines):
    """Keep the cause ahead of progress JSON, including when loading failed.

    The worker saves execution.error even on failure. Old workers and native
    crashes may only leave stdout, so inspect complete events/tracebacks before
    limiting display text. Full stdout and the raw receipt are retained by the
    caller in speaker-evidence, independently of this short user-facing error.
    """
    execution = {}
    try:
        with open(output_path, encoding="utf-8") as source:
            raw = json.load(source)
        if isinstance(raw, dict) and isinstance(raw.get("execution"), dict):
            execution = raw["execution"]
    except (OSError, ValueError):
        pass
    reason = str(execution.get("error") or "").strip()
    phase = str(execution.get("failure_stage") or "")
    ordinary = []
    for line in output_lines:
        line = str(line).strip()
        if line.startswith("MOSS_EVENT "):
            try:
                event = json.loads(line[len("MOSS_EVENT "):])
            except ValueError:
                continue
            if isinstance(event, dict) and event.get("error") and not execution.get("error"):
                reason = str(event["error"]).strip()
                phase = str(event.get("failure_stage") or event.get("phase") or "")
            continue
        if line:
            ordinary.append(line)
    if not reason:
        # Prefer an exception line over trailing warnings/cleanup/heartbeats.
        import re
        errors = [line for line in ordinary if re.match(
            r"^(?:[\w.]+(?:Error|Exception)|MemoryError|OSError|ImportError):|^fatal\s*:",
            line, re.IGNORECASE)]
        reason = errors[-1] if errors else ""
    if not reason:
        reason = ("进程退出后未生成结果文件" if returncode == 0 else "子进程未返回具体异常")
        advice = "请发送本次任务报告和 MOSS 日志以定位原因。"
    else:
        lowered = reason.lower()
        if "prompt/audio sequence exceeds max_length" in lowered:
            advice = "音频超过单次输入上限。请更新长音频分段修订；临时可将素材拆短后分别识别。"
        elif any(marker in lowered for marker in ("os error 1455", "winerror 1455", "paging file is too small", "页面文件太小")):
            advice = "Windows 虚拟内存不足。关闭游戏等程序；将虚拟内存改为“系统管理的大小”，重启后再试。"
        elif ("out of memory" in lowered and "cuda" in lowered) or "显存不足" in reason:
            advice = "本次显存分配失败。先关闭占显存的程序再试；仍失败可改用 SenseVoice 轻量主稿。"
        elif "no module named" in lowered or "dll load failed" in lowered:
            advice = "MOSS 运行环境缺少或无法加载依赖，请在模型工坊重新检查并修复运行环境。"
        else:
            advice = "请发送本次任务报告和 MOSS 日志；急用可先改用 SenseVoice 轻量主稿。"
    compact = " ".join(reason.split())
    # Fit the existing completion summary while keeping full cause in the event.
    compact = compact if len(compact) <= 110 else compact[:109] + "…"
    return f"{compact.rstrip('。')}。{advice}", reason, phase


def _read_moss_worker_payload(output_path, returncode, output_lines, label, recorder=None):
    if returncode != 0 or not os.path.isfile(output_path):
        detail, reason, phase = _moss_worker_failure(output_path, returncode, output_lines)
        if callable(recorder):
            recorder("moss_worker_failure", returncode=returncode, error=reason,
                     failure_stage=phase, log_tail="\n".join(output_lines[-30:]))
        raise RuntimeError(f"{label}失败（退出码 {returncode}）：{detail}")
    with open(output_path, "r", encoding="utf-8") as file:
        payload = json.load(file)
    _validate_moss_worker_payload(
        payload,
        producer="moss_worker",
        consumer="moss_chunk_merger",
    )
    if callable(recorder):
        recorder(
            "MOSS_RAW_SCHEMA",
            producer="moss_worker",
            consumer="moss_chunk_merger",
            shape=schema_shape(payload),
        )
    return payload


def _validate_moss_worker_payload(payload, *, producer, consumer):
    """Reject malformed worker/cache chunks before merge code dereferences them."""
    if not isinstance(payload, dict):
        raise SchemaContractError(
            producer=producer,
            consumer=consumer,
            received=payload,
            expected_schema="MOSS worker dict with non-empty flat chunks",
        )
    chunks = payload.get("chunks")
    if not isinstance(chunks, (list, tuple)) or not chunks:
        raise SchemaContractError(
            producer=producer,
            consumer=consumer,
            received=payload,
            expected_schema="MOSS worker dict with non-empty chunks: list[dict]",
        )
    flat_segments = 0
    for chunk in chunks:
        if not isinstance(chunk, dict):
            raise SchemaContractError(
                producer=producer,
                consumer=consumer,
                received=chunk,
                expected_schema="MOSS chunk dict with flat segments: list[dict]",
            )
        rows = chunk.get("segments")
        if not isinstance(rows, (list, tuple)):
            raise SchemaContractError(
                producer=producer,
                consumer=consumer,
                received=chunk,
                expected_schema="MOSS chunk dict with flat segments: list[dict]",
            )
        for row in rows:
            if not isinstance(row, dict):
                raise SchemaContractError(
                    producer=producer,
                    consumer=consumer,
                    received=row,
                    expected_schema="MOSS ASRSegment dict with start/end/text",
                )
            flat_segments += 1


def _run_moss_manifest_jobs(jobs, temp_dir, paths, legacy, title, *, force_workers=None):
    """Reject historical block requests; one task owns one full-context worker."""
    if len(jobs) != 1 or float(jobs[0].get("offset", 0)) != 0:
        raise ValueError("MOSS full_context 禁止多个独立块或非零任务起点。")
    output_path = os.path.join(temp_dir, "moss.json")
    command = [paths["moss_python"], "-I", paths["moss_worker"],
               "--audio", jobs[0]["audio"], "--output", output_path,
               "--model", MOSS_MODEL, "--title", title]
    code, lines = _run_streaming_worker(command, MOSS_TIMEOUT_SECONDS)
    return _read_moss_worker_payload(output_path, code, lines, "MOSS 整段worker",
                                   recorder=getattr(legacy, "record_run_event", None))


def _speaker_match_score(current_segments, previous_segments, local_speaker, global_speaker, legacy):
    score = 0.0
    for current in current_segments:
        if current["speaker"] != local_speaker:
            continue
        for previous in previous_segments:
            if previous["speaker"] != global_speaker:
                continue
            time_score = _time_overlap(
                float(current["start"]),
                float(current["end"]),
                float(previous["start"]),
                float(previous["end"]),
            )
            center_gap = abs(
                (float(current["start"]) + float(current["end"])) / 2.0
                - (float(previous["start"]) + float(previous["end"])) / 2.0
            )
            if time_score <= 0.0 and center_gap > 1.0:
                continue
            similarity = legacy.asr_consensus_similarity(current["text"], previous["text"])
            score += similarity * (0.20 + time_score) * max(0.20, 1.0 - center_gap / 2.0)
    return score


def _map_chunk_speakers(
    chunk_segments,
    previous_segments,
    known_speakers,
    next_speaker_id,
    legacy,
    local_embeddings=None,
    global_embeddings=None,
):
    local_speakers = sorted({item["speaker"] for item in chunk_segments})
    if not previous_segments:
        mapping = {}
        for local in local_speakers:
            mapping[local] = f"S{next_speaker_id:02d}"
            next_speaker_id += 1
        return mapping, next_speaker_id

    mapping = {}
    used_global = set()
    local_embeddings = local_embeddings or {}
    global_embeddings = global_embeddings or {}

    # MOSS 每块会重新编号；声纹相似度先负责身份延续，文字重叠只作后备。
    voice_candidates = []
    for local in local_speakers:
        local_embedding = local_embeddings.get(local)
        if local_embedding is None:
            continue
        for global_speaker, global_embedding in global_embeddings.items():
            similarity = float(np.dot(local_embedding, global_embedding))
            if similarity >= SPEAKER_EMBEDDING_MIN_SIMILARITY:
                voice_candidates.append((similarity, local, global_speaker))
    for _, local, global_speaker in sorted(voice_candidates, reverse=True):
        if local in mapping or global_speaker in used_global:
            continue
        mapping[local] = global_speaker
        used_global.add(global_speaker)

    candidates = []
    previous_speakers = sorted({item["speaker"] for item in previous_segments})
    for local in local_speakers:
        if local in mapping:
            continue
        for global_speaker in previous_speakers:
            if global_speaker in used_global:
                continue
            score = _speaker_match_score(
                chunk_segments, previous_segments, local, global_speaker, legacy
            )
            if score >= 0.18:
                candidates.append((score, local, global_speaker))
    for _, local, global_speaker in sorted(candidates, reverse=True):
        if local in mapping or global_speaker in used_global:
            continue
        mapping[local] = global_speaker
        used_global.add(global_speaker)

    # 重叠区恰好静音时没有文字可比；同名标签作为保守后备，避免主播被切成多个全局标签。
    for local in local_speakers:
        if local not in mapping and local in known_speakers and local not in used_global:
            mapping[local] = local
            used_global.add(local)
    for local in local_speakers:
        if local in mapping:
            continue
        while f"S{next_speaker_id:02d}" in known_speakers or f"S{next_speaker_id:02d}" in used_global:
            next_speaker_id += 1
        mapping[local] = f"S{next_speaker_id:02d}"
        used_global.add(mapping[local])
        next_speaker_id += 1
    return mapping, next_speaker_id


def _speaker_group_signal(chunk, local_speaker, chunk_index, chunk_count, audio_seconds, shared_audio, legacy):
    offset = float(chunk.get("offset", 0.0))
    duration = float(chunk.get("duration", 0.0))
    owned_start = offset if chunk_index == 0 else offset + MOSS_CHUNK_OVERLAP_SECONDS / 2.0
    chunk_end = min(audio_seconds, offset + duration)
    owned_end = chunk_end if chunk_index == chunk_count - 1 else chunk_end - MOSS_CHUNK_OVERLAP_SECONDS / 2.0
    rows = []
    for raw in chunk.get("segments", []):
        if str(raw.get("speaker") or "S00").strip("[] ") != local_speaker:
            continue
        start = max(0.0, offset + float(raw["start"]))
        end = min(audio_seconds, max(start + 0.01, offset + float(raw["end"])))
        center = (start + end) / 2.0
        if owned_start <= center < owned_end or (chunk_index == chunk_count - 1 and center <= owned_end):
            rows.append((start, end))
    rows.sort(key=lambda item: min(4.0, item[1] - item[0]), reverse=True)
    pieces = []
    remaining = int(SPEAKER_EMBEDDING_MAX_AUDIO_SECONDS * legacy.AUDIO_SAMPLE_RATE)
    for start, end in rows:
        left = max(0, int((start + 0.08) * legacy.AUDIO_SAMPLE_RATE))
        right = min(len(shared_audio), int((end - 0.08) * legacy.AUDIO_SAMPLE_RATE))
        if right - left < int(0.35 * legacy.AUDIO_SAMPLE_RATE):
            continue
        piece = np.asarray(shared_audio[left:right], dtype=np.float32)[:remaining]
        pieces.append(piece)
        remaining -= len(piece)
        if remaining <= 0:
            break
    if not pieces:
        return None
    signal = np.concatenate(pieces)
    peak = float(np.max(np.abs(signal)))
    return signal / max(peak, 1e-4)


def _analyze_scoped_voiceprints(rows, audio, legacy, paths, cancelled, *, segment_review=False):
    from twobyteasr.recognition.scoped_voiceprint import analyze_audio, sample_windows
    from twobyteasr.recognition.service import CancelledError

    if cancelled():
        raise CancelledError('声纹分析已取消')
    if len({item['label'] for item in sample_windows(rows)}) < 2:
        return None
    worker = os.path.join(legacy.SCRIPT_DIR, 'workers', 'speaker_embed_worker.py')
    if not os.path.isfile(worker):
        worker = os.path.join(legacy.SCRIPT_DIR, 'speaker_embed_worker.py')
    return analyze_audio(rows, audio, model_dir=paths['speaker_embedding'],
        main_python=paths['main_python'], worker_path=worker, cancel_check=cancelled, **({"segment_review":True} if segment_review else {}))


def start_scoped_voiceprint_review(stack, segments, audio, legacy, context, paths, *, segment_review=False):
    """Start from immutable source speech ranges and join before task teardown."""
    from concurrent.futures import ThreadPoolExecutor

    def word_times(word):
        get = word.get if isinstance(word, dict) else lambda k: getattr(word, k, None)
        return dict(start=get('start'), end=get('end'))
    rows = tuple(dict(start=row.start, end=row.end, speaker=row.speaker,confidence=getattr(row,"confidence",None),
                      words=tuple(word_times(w) for w in getattr(row, 'words', ()) or ()))
                 for row in segments)
    stop = threading.Event()
    token = getattr(context, 'cancellation_token', None)
    pool = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix='scoped-voiceprint'))
    stack.callback(stop.set)
    legacy.record_run_event('scoped_voiceprint_started', source='aligned_speech_ranges')
    return pool.submit(_analyze_scoped_voiceprints, rows, audio, legacy, paths,
                       lambda: stop.is_set() or bool(getattr(token, 'is_cancelled', False)), **({'segment_review':True} if segment_review else {}))


def review_scoped_voiceprints(cues, audio, legacy, context, paths, processing, audit_branch, *, future=None, source_rows=()):
    """Publish speaker candidates only after checking the final timeline."""
    from twobyteasr.recognition.service import CancelledError
    from twobyteasr.recognition.scoped_voiceprint import VERSION, acoustic_rows, constrain_to_final_cues
    token = getattr(context, 'cancellation_token', None)
    cancelled = lambda: bool(getattr(token, 'is_cancelled', False))
    try:
        source_rows = tuple(source_rows)
        review = future.result() if future is not None else None
        if not review:
            review = _analyze_scoped_voiceprints(source_rows or acoustic_rows(cues), audio, legacy, paths, cancelled)
        if cancelled():
            raise CancelledError('声纹分析已取消')
        if not review:
            legacy.record_run_event('recognition_branch_skipped', branch='voiceprint',
                                    reason='insufficient_api_speaker_speech_samples')
            return
        audit_branch('voiceprint')
        if future is not None or review.get('version') == VERSION:
            review = constrain_to_final_cues(review, cues, source_rows=source_rows)
        if review.get('segment_decisions') and not processing.get('preserve_detected_tracks'):
            by_source={(r['old'],round(r['start']*1000),round(r['end']*1000)):r for r in review['segment_decisions']}
            changed=[]
            for cue in cues:
                spans=getattr(cue,'source_spans',()) or ()
                keys={(s.get('speaker_id'),*(round(t*1000) for t in s.get('source_time',()))) for s in spans}
                match=by_source.get(next(iter(keys))) if len(keys)==1 else None
                if not match or cue.speaker!=match['old'] or getattr(cue,'timing_locked',False): continue
                cue.speaker=match['new']
                changed.append(dict(match,cue_id=str(cue.cue_id),text=cue.text))
            if changed:
                context.speaker_recovery['segment_reassignments']=changed
                mixed={r['old'] for r in changed}
                review=dict(review,automatic_groups=[g for g in review.get('automatic_groups',[]) if not mixed.intersection(g)])
                review=constrain_to_final_cues(review,cues)
        processing['voiceprint_review'] = review
        automatic = review.get('automatic_groups') or []
        legacy.record_run_event('scoped_voiceprint_review', groups=review.get('groups', []),
            automatic_groups=automatic, samples=sum(review.get('sample_counts', {}).values()),
            excluded=review.get('excluded', {}), conflicts=len(review.get('conflicts', [])),
            sample_counts=review.get('sample_counts', {}), self_consistency=review.get('self_consistency', {}),
            automatic_support=review.get('automatic_support', []),
            identity_confirmed=False, text_transcription_repeated=False)
        if automatic and not processing.get('preserve_detected_tracks'):
            merged = sum(len(group) - 1 for group in automatic)
            legacy.add_review_item(0.0, '说话人声纹归并',
                f'声纹比对找到 {len(automatic)} 组可自动归并的说话人，新工程将归并 {merged} 个分片标签。'
                '字幕正文和声学证据会保留。可在说话人管理里将「已并入」的标签设为「主要」来拆开。',
                priority=3, severity='info')
    except CancelledError:
        raise
    except Exception as exc:  # Preserve original scoped labels on model failure.
        processing['voiceprint_review'] = {'status':'unavailable', 'reason':str(exc)[:300]}
        legacy.record_run_event('scoped_voiceprint_unavailable', error=str(exc)[:300],
                                original_labels_retained=True)
        legacy.add_review_item(0.0, '跨片声纹待复核', '声纹比对未完成，已保留原始标签；可在说话人管理中试听和重试。',
                               priority=2, severity='warning')


def _compute_chunk_speaker_embeddings(chunks, shared_audio, audio_seconds, legacy):
    if len(chunks) <= 1 or shared_audio is None:
        return {}
    paths = _script_paths(legacy)
    model_dir = paths["speaker_embedding"]
    if not os.path.isfile(os.path.join(model_dir, "embedding_model.ckpt")):
        raise RuntimeError("缺少 ECAPA 声纹模型，已停止分块说话人拼接。")
    if getattr(sys, "frozen", False):
        audio_npy = str(getattr(shared_audio, "filename", "") or "")
        return _compute_chunk_speaker_embeddings_subprocess(
            chunks, audio_seconds, model_dir, legacy, audio_npy
        )
    try:
        import warnings

        import torch
        import torchaudio

        # SpeechBrain 1.0.3 仍查询已被新版 torchaudio 移除的旧接口；
        # 本流程直接传入张量，不调用其音频加载器，因此声明 soundfile 后端即可兼容。
        if not hasattr(torchaudio, "list_audio_backends"):
            torchaudio.list_audio_backends = lambda: ["soundfile"]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from speechbrain.inference.speaker import EncoderClassifier
            from speechbrain.utils.fetching import LocalStrategy

            encoder = EncoderClassifier.from_hparams(
                source=model_dir,
                savedir=model_dir,
                overrides={"pretrained_path": model_dir},
                local_strategy=LocalStrategy.NO_LINK,
                run_opts={"device": "cpu"},
            )
        keys = []
        signals = []
        for chunk_index, chunk in enumerate(chunks):
            local_speakers = sorted(
                {str(item.get("speaker") or "S00").strip("[] ") for item in chunk.get("segments", [])}
            )
            for local_speaker in local_speakers:
                signal = _speaker_group_signal(
                    chunk,
                    local_speaker,
                    chunk_index,
                    len(chunks),
                    audio_seconds,
                    shared_audio,
                    legacy,
                )
                if signal is None:
                    continue
                keys.append((chunk_index, local_speaker))
                signals.append(torch.from_numpy(signal))
        if not signals:
            return {}
        lengths = torch.tensor([len(item) for item in signals], dtype=torch.float32)
        padded = torch.nn.utils.rnn.pad_sequence(signals, batch_first=True)
        relative_lengths = lengths / padded.shape[1]
        with torch.inference_mode():
            matrix = encoder.encode_batch(padded, relative_lengths).squeeze(1)
            matrix = torch.nn.functional.normalize(matrix, dim=-1).cpu().numpy()
        print(f"   [完成] ECAPA 声纹：{len(keys)} 个分块说话人嵌入。")
        return {key: vector for key, vector in zip(keys, matrix)}
    except Exception as exc:
        raise RuntimeError(f"ECAPA 声纹失败，已停止以避免说话人串号：{exc}") from exc
    finally:
        gc.collect()


def _compute_chunk_speaker_embeddings_subprocess(chunks, audio_seconds, model_dir, legacy, audio_npy):
    """P8C-R3.1: ECAPA in the main runtime venv via subprocess (frozen mode)."""
    from twobyteasr.system.processes import main_python_executable, run_speaker_embed_worker

    main_python = main_python_executable()
    if not main_python or not os.path.isfile(main_python):
        raise RuntimeError("ECAPA 声纹失败：主运行环境 Python 未找到（无法计算说话人嵌入）。")
    pipeline_dir = os.path.dirname(os.path.abspath(__file__))
    worker_path = os.path.join(pipeline_dir, "workers", "speaker_embed_worker.py")
    if not os.path.isfile(worker_path):
        worker_path = os.path.join(pipeline_dir, "speaker_embed_worker.py")
    manifest = {
        "audio_npy": audio_npy,
        "sample_rate": int(legacy.AUDIO_SAMPLE_RATE),
        "model_dir": model_dir,
        "max_audio_seconds": SPEAKER_EMBEDDING_MAX_AUDIO_SECONDS,
        "chunk_overlap_seconds": MOSS_CHUNK_OVERLAP_SECONDS,
        "audio_seconds": float(audio_seconds),
        "chunks": [
            {
                "offset": float(chunk.get("offset", 0.0)),
                "duration": float(chunk.get("duration", 0.0)),
                "segments": list(chunk.get("segments", [])),
            }
            for chunk in chunks
        ],
    }
    raw = run_speaker_embed_worker(
        worker_path=worker_path,
        main_python=main_python,
        manifest=manifest,
    )
    embeddings = {}
    for key, vector in raw.items():
        chunk_text, local = str(key).split("|", 1)
        embeddings[(int(chunk_text), local)] = np.asarray(vector, dtype=np.float32)
    print(f"   [完成] ECAPA 声纹（子进程）：{len(embeddings)} 个分块说话人嵌入。")
    return embeddings


def _transient_host_candidates(moss_segments, host_speakers, legacy):
    """只挑出极短、极少出现且压在另一说话人上的临时 MOSS 标签。"""
    label_counts = {}
    for row in moss_segments:
        speaker = str(row.get("speaker") or "S00")
        label_counts[speaker] = label_counts.get(speaker, 0) + 1
    candidates = []
    for row in moss_segments:
        speaker = str(row.get("speaker") or "S00")
        if speaker in host_speakers or label_counts.get(speaker, 0) > TRANSIENT_HOST_MAX_LABEL_SEGMENTS:
            continue
        start = float(row["start"])
        end = float(row["end"])
        if end - start < 0.45 or end - start > TRANSIENT_HOST_MAX_DURATION_SECONDS:
            continue
        text = legacy.content_only(row.get("text", ""))
        if not text or len(text) > TRANSIENT_HOST_MAX_CHARS:
            continue
        if not any(
            other is not row
            and str(other.get("speaker") or "S00") != speaker
            and (
                _time_overlap(start, end, float(other["start"]), float(other["end"]))
                >= TRANSIENT_HOST_MIN_CROSS_SPEAKER_OVERLAP
                or (
                    float(other["end"]) >= start - TRANSIENT_HOST_NEARBY_PAD_SECONDS
                    and float(other["start"]) <= end + TRANSIENT_HOST_NEARBY_PAD_SECONDS
                )
            )
            for other in moss_segments
        ):
            continue
        candidates.append(row)
    return candidates


def _speaker_signal_from_rows(rows, shared_audio, legacy, max_seconds, trim_seconds=0.08):
    pieces = []
    remaining = int(max_seconds * legacy.AUDIO_SAMPLE_RATE)
    for row in rows:
        start = float(row["start"])
        end = float(row["end"])
        left = max(0, int((start + trim_seconds) * legacy.AUDIO_SAMPLE_RATE))
        right = min(len(shared_audio), int((end - trim_seconds) * legacy.AUDIO_SAMPLE_RATE))
        if right - left < int(0.35 * legacy.AUDIO_SAMPLE_RATE):
            left = max(0, int(start * legacy.AUDIO_SAMPLE_RATE))
            right = min(len(shared_audio), int(end * legacy.AUDIO_SAMPLE_RATE))
        if right - left < int(0.30 * legacy.AUDIO_SAMPLE_RATE):
            continue
        piece = np.asarray(shared_audio[left:right], dtype=np.float32)[:remaining]
        if not len(piece):
            # 防御：长度门槛变化后切片可能为空；continue 而非 break，
            # 避免错误截断后续更短但仍可用的片段。
            continue
        pieces.append(piece)
        remaining -= len(piece)
        if remaining <= 0:
            break
    if not pieces:
        return None
    signal = np.concatenate(pieces)
    peak = float(np.max(np.abs(signal)))
    return signal / max(peak, 1e-4)


def _clean_host_prototype_signal(moss_segments, host_speaker, shared_audio, legacy):
    rows = []
    for row in moss_segments:
        if str(row.get("speaker") or "S00") != host_speaker:
            continue
        start = float(row["start"])
        end = float(row["end"])
        if end - start < 0.75:
            continue
        if any(
            other is not row
            and str(other.get("speaker") or "S00") != host_speaker
            and _time_overlap(start, end, float(other["start"]), float(other["end"]))
            >= TRANSIENT_HOST_MIN_CROSS_SPEAKER_OVERLAP
            for other in moss_segments
        ):
            continue
        rows.append(row)
    rows.sort(key=lambda row: float(row["end"]) - float(row["start"]), reverse=True)
    return _speaker_signal_from_rows(
        rows,
        shared_audio,
        legacy,
        SPEAKER_EMBEDDING_MAX_AUDIO_SECONDS,
    )


def _encode_speaker_signals(encoder, signals):
    import torch

    tensors = [torch.from_numpy(np.asarray(signal, dtype=np.float32)) for signal in signals]
    lengths = torch.tensor([len(item) for item in tensors], dtype=torch.float32)
    padded = torch.nn.utils.rnn.pad_sequence(tensors, batch_first=True)
    with torch.inference_mode():
        matrix = encoder.encode_batch(padded, lengths / padded.shape[1]).squeeze(1)
        matrix = torch.nn.functional.normalize(matrix, dim=-1).cpu().numpy()
    return matrix


def _rescue_transient_host_segments(moss_segments, host_speakers, shared_audio, legacy):
    """以双重保守门槛找回重叠时被 MOSS 临时拆出的主播短句。"""
    if shared_audio is None or len(host_speakers) < 2:
        return 0
    candidates = _transient_host_candidates(moss_segments, host_speakers, legacy)
    if not candidates:
        return 0
    prototype_signals = []
    usable_hosts = []
    for host_speaker in host_speakers:
        signal = _clean_host_prototype_signal(
            moss_segments, host_speaker, shared_audio, legacy
        )
        if signal is None:
            continue
        usable_hosts.append(host_speaker)
        prototype_signals.append(signal)
    if len(usable_hosts) < 2:
        print("   [声纹保守补漏] 主播干净声纹不足，跳过临时标签认领。")
        return 0
    candidate_rows = []
    candidate_signals = []
    for row in candidates:
        signal = _speaker_signal_from_rows(
            [row],
            shared_audio,
            legacy,
            TRANSIENT_HOST_MAX_DURATION_SECONDS,
        )
        if signal is None:
            continue
        candidate_rows.append(row)
        candidate_signals.append(signal)
    if not candidate_signals:
        return 0
    paths = _script_paths(legacy)
    model_dir = paths["speaker_embedding"]
    try:
        import warnings
        import torchaudio

        if not hasattr(torchaudio, "list_audio_backends"):
            torchaudio.list_audio_backends = lambda: ["soundfile"]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from speechbrain.inference.speaker import EncoderClassifier
            from speechbrain.utils.fetching import LocalStrategy

            encoder = EncoderClassifier.from_hparams(
                source=model_dir,
                savedir=model_dir,
                overrides={"pretrained_path": model_dir},
                local_strategy=LocalStrategy.NO_LINK,
                run_opts={"device": "cpu"},
            )
        matrix = _encode_speaker_signals(
            encoder,
            prototype_signals + candidate_signals,
        )
    except Exception as exc:
        print(f"   [声纹保守补漏] ECAPA 不可用，本次跳过临时标签认领：{exc}")
        return 0
    finally:
        gc.collect()
    prototypes = matrix[: len(prototype_signals)]
    rescued = 0
    rejected = 0
    for row, vector in zip(candidate_rows, matrix[len(prototype_signals) :]):
        scores = np.asarray(vector @ prototypes.T, dtype=np.float32)
        ranking = np.argsort(scores)[::-1]
        best_index = int(ranking[0])
        second_score = float(scores[int(ranking[1])])
        best_score = float(scores[best_index])
        margin = best_score - second_score
        if best_score < TRANSIENT_HOST_MIN_SIMILARITY or margin < TRANSIENT_HOST_MIN_MARGIN:
            rejected += 1
            continue
        original_speaker = str(row.get("speaker") or "S00")
        row["speaker"] = usable_hosts[best_index]
        row["speaker_rescued_from"] = original_speaker
        row["speaker_rescue_score"] = round(best_score, 3)
        row["speaker_rescue_margin"] = round(margin, 3)
        rescued += 1
    if rescued or rejected:
        print(
            f"   [声纹保守补漏] 找回 {rescued} 个主播短句；"
            f"拒绝 {rejected} 个不够确定的临时标签。"
        )
    return rescued


def _drop_redundant_cover_segments(segments, legacy):
    """去掉“一个长段又覆盖同说话人多个短段”的分块边界重复。"""
    ordered = sorted(segments, key=lambda item: (float(item["start"]), float(item["end"])))
    cover_index_lookup = TimeWindowIndex(ordered)
    dropped = set()
    for cover_index, cover in enumerate(ordered):
        cover_text = legacy.content_only(cover.get("text", ""))
        cover_start = float(cover["start"])
        cover_end = float(cover["end"])
        cover_duration = max(0.01, cover_end - cover_start)
        if len(cover_text) < 4:
            continue
        pieces = []
        for piece_index in cover_index_lookup.indices(cover_start, cover_end):
            piece = ordered[piece_index]
            if piece_index == cover_index or piece_index in dropped:
                continue
            if str(piece.get("speaker") or "S00") != str(cover.get("speaker") or "S00"):
                continue
            piece_start = float(piece["start"])
            piece_end = float(piece["end"])
            piece_duration = max(0.01, piece_end - piece_start)
            if piece_start < cover_start - 0.12 or piece_end > cover_end + 0.12:
                continue
            if piece_duration >= cover_duration * 0.90:
                continue
            if _time_overlap(cover_start, cover_end, piece_start, piece_end) / piece_duration < 0.85:
                continue
            piece_text = legacy.content_only(piece.get("text", ""))
            if piece_text:
                pieces.append((piece_start, piece_end, piece_text))
        if len(pieces) < 2:
            continue
        pieces.sort(key=lambda item: (item[0], item[1]))
        piece_text = "".join(item[2] for item in pieces)
        if not (0.62 <= len(piece_text) / max(1, len(cover_text)) <= 1.45):
            continue
        covered = 0.0
        interval_start = None
        interval_end = None
        for start, end, _ in pieces:
            if interval_start is None:
                interval_start, interval_end = start, end
            elif start <= interval_end:
                interval_end = max(interval_end, end)
            else:
                covered += interval_end - interval_start
                interval_start, interval_end = start, end
        if interval_start is not None:
            covered += interval_end - interval_start
        similarity = legacy.asr_consensus_similarity(cover_text, piece_text)
        if covered / cover_duration < 0.52 or similarity < 0.76:
            continue
        dropped.add(cover_index)
        print(
            f"   [分块去重] {cover_start:.2f}-{cover_end:.2f}s {cover.get('speaker', 'S00')} "
            f"长段与 {len(pieces)} 个短段重复，保留短段精细边界。"
        )
    kept = [item for index, item in enumerate(ordered) if index not in dropped]
    return _strip_partial_duplicate_covers(kept, legacy)


def _content_positions(text, legacy):
    """把 text 中每个可计数字符的位置映射成 content_only 序列的下标。"""
    positions = []
    content = legacy.content_only(text)
    cursor = 0
    for index, char in enumerate(text):
        if cursor < len(content) and legacy.content_only(char) == content[cursor]:
            positions.append(index)
            cursor += 1
    return positions if cursor == len(content) else []


def _strip_partial_duplicate_covers(segments, legacy):
    """剥掉同说话人“长段文本部分包含相邻短段文本”的残留重复。

    现有全有全无去重只处理“多个时间完全包含的短段拼出长段大部分文字”。
    真实数据里还有三种漏网形态（见 2026-09-03 s4前瞻 取证）：
    短段在时间上越过长段边界、只有一个短段、或只覆盖长段开头/结尾的一部分。
    这里按“同说话人 + 时间重叠 + 短段文本是长段文本的连续子串（≥6 字）”
    逐对剥离长段中被覆盖的字符区间；≥85% 被覆盖时长段整段删除。
    不剥离会让下游同说话人 cue 相互碰撞，被 normalize 推成 0.35s 阶梯串。
    """
    ordered = sorted(segments, key=lambda item: (float(item["start"]), float(item["end"])))
    if len(ordered) < 2:
        return segments
    survivors = [dict(item) for item in ordered]
    # 时长优先：完全相同的重复对先扫描长的那条并整段删除，短的那条保留。
    scan_order = sorted(
        range(len(survivors)),
        key=lambda index: (
            -(float(survivors[index]["end"]) - float(survivors[index]["start"])),
            index,
        ),
    )
    alive = [True] * len(survivors)
    stripped_logs = []
    for cover_index in scan_order:
        cover = survivors[cover_index]
        if not alive[cover_index]:
            continue
        cover_text = str(cover.get("text", ""))
        cover_content = legacy.content_only(cover_text)
        if len(cover_content) < 6:
            continue
        cover_start = float(cover["start"])
        cover_end = float(cover["end"])
        cover_duration = max(0.01, cover_end - cover_start)
        covered = [False] * len(cover_content)
        matched_pieces = []  # (content_pos, content_len, piece_start, piece_end)
        for piece_index, piece in enumerate(survivors):
            if piece_index == cover_index or not alive[piece_index]:
                continue
            if str(piece.get("speaker") or "S00") != str(cover.get("speaker") or "S00"):
                continue
            piece_start = float(piece["start"])
            piece_end = float(piece["end"])
            # 允许短段在时间上越过长段边界（S03 案例重叠比仅 0.46）：
            # 定位由下方“映射时间与短段相邻”校验和 ≥6 连续字重合保证。
            shared_seconds = _time_overlap(cover_start, cover_end, piece_start, piece_end)
            if shared_seconds < 0.25:
                continue
            piece_content = legacy.content_only(piece.get("text", ""))
            if len(piece_content) < 6:
                continue
            # 短段文本可能与长段只部分重合（短段=长段子串+额外内容，或反之），
            # 用最长公共连续子串对齐；≥6 个连续汉字/字母的精确重合已足够强。
            match = SequenceMatcher(
                None, cover_content, piece_content, autojunk=False
            ).find_longest_match(0, len(cover_content), 0, len(piece_content))
            if match.size < 6:
                continue
            # 2026-12-28：同一句话连说几遍时，两行只会在交界处叠一点点。叠住的时间
            # 说不完这些字，就是又说了一遍，不是重送的副本，不能删。
            repeated = piece_content[match.b : match.b + match.size]
            letter, other = COPY_MIN_SECONDS_PER_CHARACTER
            if shared_seconds < sum(letter if char.isascii() else other for char in repeated):
                continue
            # 公共子串在长段里可能出现几次；取时间上最接近短段的那一次，
            # 并仍要求映射时间与短段相邻。
            spoken_at = piece_start + (piece_end - piece_start) * match.b / len(piece_content)
            places = [
                place
                for place in range(len(cover_content) - match.size + 1)
                if cover_content.startswith(repeated, place)
            ]
            pos = min(places, key=lambda place: abs(cover_start + cover_duration * place / len(cover_content) - spoken_at))
            mapped_start = cover_start + cover_duration * pos / len(cover_content)
            if abs(mapped_start - piece_start) > 10.0:
                continue
            for offset in range(pos, pos + match.size):
                covered[offset] = True
            matched_pieces.append((pos, match.size, piece_start, piece_end))
        covered_count = sum(covered)
        if covered_count == 0:
            continue
        if covered_count / len(cover_content) >= 0.85:
            alive[cover_index] = False
            stripped_logs.append(
                f"{cover_start:.2f}-{cover_end:.2f}s {cover.get('speaker', 'S00')} "
                f"整段与短段重复（{covered_count}/{len(cover_content)} 字），删除长段"
            )
            continue
        positions = _content_positions(cover_text, legacy)
        if len(positions) != len(cover_content):
            continue
        kept_chars = []
        content_cursor = 0
        keep_last_content = True
        for index, char in enumerate(cover_text):
            if content_cursor < len(positions) and index == positions[content_cursor]:
                keep_last_content = not covered[content_cursor]
                if keep_last_content:
                    kept_chars.append(char)
                content_cursor += 1
            elif keep_last_content:
                # 标点跟随它前面的正文字符一起保留或删除。
                kept_chars.append(char)
        kept_content_count = len(cover_content) - covered_count
        if kept_content_count < 2 or len(legacy.content_only("".join(kept_chars))) < 2:
            alive[cover_index] = False
            stripped_logs.append(
                f"{cover_start:.2f}-{cover_end:.2f}s {cover.get('speaker', 'S00')} "
                "剥掉重复文字后已无正文，删除长段"
            )
            continue
        new_start, new_end = cover_start, cover_end
        prefix_stripped = covered[0]
        suffix_stripped = covered[-1]
        minimum = float(getattr(legacy, "MIN_SUBTITLE_SECONDS", 0.35))
        if suffix_stripped:
            block_start = len(covered)
            while block_start > 0 and covered[block_start - 1]:
                block_start -= 1
            block_pieces = [
                (pos, piece_start)
                for pos, _length, piece_start, _piece_end in matched_pieces
                if pos >= block_start
            ]
            earliest = min((piece_start for _pos, piece_start in block_pieces), default=cover_end)
            new_end = min(cover_end, max(cover_start + minimum, earliest))
        if prefix_stripped:
            block_end = 0
            while block_end < len(covered) and covered[block_end]:
                block_end += 1
            block_pieces = [
                (pos, piece_end)
                for pos, length, _piece_start, piece_end in matched_pieces
                if pos + length <= block_end
            ]
            latest = max((piece_end for _pos, piece_end in block_pieces), default=cover_start)
            new_start = max(cover_start, min(cover_end - minimum, latest))
        if new_end - new_start < 0.05:
            alive[cover_index] = False
            stripped_logs.append(
                f"{cover_start:.2f}-{cover_end:.2f}s {cover.get('speaker', 'S00')} "
                "剥掉重复文字后时间跨度不足，删除长段"
            )
            continue
        cover["text"] = "".join(kept_chars)
        cover["start"] = round(float(new_start), 3)
        cover["end"] = round(float(new_end), 3)
        stripped_logs.append(
            f"{cover_start:.2f}-{cover_end:.2f}s {cover.get('speaker', 'S00')} "
            f"长段剥掉 {covered_count} 个重复字，保留 {kept_content_count} 字"
            f"（{cover['start']:.2f}-{cover['end']:.2f}s）"
        )
    if stripped_logs:
        print(f"   [部分去重] 剥掉 {len(stripped_logs)} 个同说话人重复覆盖：")
        for line in stripped_logs:
            print(f"     - {line}")
    return [item for index, item in enumerate(survivors) if alive[index]]


def _report_window_seams(seams, legacy):
    """One review item per join that a person should hear; every join goes into the run record."""
    legacy.record_run_event("moss_window_seams", seams=len(seams), doubts=sum(len(seam["doubts"]) for seam in seams),
                            details=[dict(start=seam["start"], end=seam["end"], cuts=seam["cuts"], doubts=seam["doubts"]) for seam in seams])
    review = getattr(legacy, "add_review_item", None)
    for seam in seams:
        doubts = seam["doubts"]
        if not doubts or review is None:
            continue
        kept = [row["text"] for row in doubts if row["adopted"] and row["kind"] == "one_window"]
        cut_off = [row["text"] for row in doubts if row["kind"] == "cut_off"]
        left_out = [row["text"] for row in doubts if not row["adopted"] and row["kind"] != "differs"]
        differs = [row["text"] for row in doubts if row["kind"] == "differs"]
        parts = []
        if kept:
            parts.append("只有一段听到、已保留：" + "／".join(kept[:4]))
        if cut_off:
            parts.append("只有一段在边缘听到、可能不完整、已保留：" + "／".join(cut_off[:4]))
        if left_out:
            parts.append("只有一段听到或像是重复收尾、没有采用：" + "／".join(left_out[:4]))
        if differs:
            parts.append("两段听到的不一样、没有采用的写法：" + "／".join(differs[:4]))
        if any(row["kind"] == "cut" for row in doubts):
            parts.append("两段在这里的文字对不齐，请听一下前后有没有少字")
        if any(row["kind"] == "time" for row in doubts):
            parts.append("这一句的起止时间只能估到前后两句之间，请看一下时间")
        review(doubts[0]["start"], "分段接合待复核",
               f"长录音两段识别的重叠处（{seam['start']:.1f}–{seam['end']:.1f} 秒）" + "；".join(parts) + "。",
               text=(kept + cut_off + left_out + differs + [""])[0], priority=2,
               ranges=[[row["start"], row["end"], row["text"], row["adopted"]] for row in doubts])


def _merge_moss_chunks(payload, audio_seconds, legacy, shared_audio=None):
    _validate_moss_worker_payload(
        payload,
        producer="moss_worker",
        consumer="moss_chunk_merger",
    )
    chunks = list(payload["chunks"])
    raw_segment_count = sum(len(chunk.get("segments", [])) for chunk in chunks)
    nested_lists = sum(
        1
        for chunk in chunks
        for row in chunk.get("segments", [])
        if isinstance(row, (list, tuple))
    )
    if nested_lists:
        raise SchemaContractError(
            producer="moss_worker",
            consumer="moss_chunk_merger",
            received=payload,
            expected_schema="MOSS chunks with flat ASRSegment dict rows",
            sample_shape={"raw_chunks": len(chunks), "flat_segments": raw_segment_count, "nested_lists": nested_lists},
        )
    from twobyteasr.recognition.last_good_result import optional
    # Without voiceprints the labels still follow the overlapping words; who
    # spoke is then listed for a person, and every recognized word is kept.
    chunk_embeddings = optional(
        lambda: _compute_chunk_speaker_embeddings(chunks, shared_audio, audio_seconds, legacy),
        None, legacy, step='chunk_voiceprints', default={}, category='跨片声纹待复核',
        detail='声纹比对没有完成，各段说话人只按重叠处的文字接起来，可能标错人；可以在说话人管理里试听和合并。')
    windows = []
    previous_full = []
    known_speakers = set()
    next_speaker_id = 1
    global_embeddings = {}
    chunk_summaries = []
    for chunk_index, chunk in enumerate(chunks):
        offset = float(chunk.get("offset", 0.0))
        duration = float(chunk.get("duration", 0.0))
        current_full = []
        for raw in chunk.get("segments", []):
            text = legacy.clean_subtitle_text(raw.get("text", ""))
            if not legacy.content_only(text):
                continue
            start = max(0.0, offset + float(raw["start"]))
            end = min(audio_seconds, max(start + 0.01, offset + float(raw["end"])))
            current_full.append(
                {
                    "start": start,
                    "end": end,
                    "speaker": str(raw.get("speaker") or "S00").strip("[] ") or "S00",
                    "text": text,
                }
            )
        local_embeddings = {
            local: vector
            for (embedding_chunk_index, local), vector in chunk_embeddings.items()
            if embedding_chunk_index == chunk_index
        }
        mapping, next_speaker_id = _map_chunk_speakers(
            current_full,
            previous_full,
            known_speakers,
            next_speaker_id,
            legacy,
            local_embeddings=local_embeddings,
            global_embeddings=global_embeddings,
        )
        voice_scores = {}
        from twobyteasr.recognition.speech_coverage import recovery_speaker
        for local in list(mapping):
            if recovery_speaker(local):
                mapping[local] = local
        for local, global_speaker in mapping.items():
            vector = local_embeddings.get(local)
            if vector is None:
                continue
            previous_embedding = global_embeddings.get(global_speaker)
            if previous_embedding is not None:
                voice_scores[local] = round(float(np.dot(vector, previous_embedding)), 3)
                blended = previous_embedding * 0.35 + vector * 0.65
                global_embeddings[global_speaker] = blended / max(1e-8, np.linalg.norm(blended))
            else:
                voice_scores[local] = 1.0
                global_embeddings[global_speaker] = vector
        for item in current_full:
            item["speaker"] = mapping[item["speaker"]]
        known_speakers.update(mapping.values())

        windows.append((offset, min(audio_seconds, offset + duration), current_full))
        previous_full = current_full
        chunk_summaries.append(
            {
                "chunk_id": chunk.get("chunk_id", chunk_index + 1),
                "offset": offset,
                "duration": duration,
                "generated_tokens": int(chunk.get("generated_tokens", 0)),
                "speaker_map": mapping,
                "speaker_voice_scores": voice_scores,
            }
        )

    from twobyteasr.recognition.window_seams import join_windows
    from twobyteasr.subtitle_rules.chinese_script import fold
    joined = join_windows(windows, content=legacy.content_only, fold=lambda text: fold(text).casefold())
    merged = sorted(joined.rows, key=lambda item: (item["start"], item["end"]))
    _report_window_seams(joined.seams, legacy)
    deduplicated = []
    for item in merged:
        if deduplicated:
            previous = deduplicated[-1]
            overlap = _time_overlap(item["start"], item["end"], previous["start"], previous["end"])
            smaller = max(0.01, min(item["end"] - item["start"], previous["end"] - previous["start"]))
            if (
                item["speaker"] == previous["speaker"]
                and overlap / smaller >= 0.65
                and legacy.asr_consensus_similarity(item["text"], previous["text"]) >= 0.78
            ):
                if len(legacy.content_only(item["text"])) > len(legacy.content_only(previous["text"])):
                    deduplicated[-1] = item
                continue
        deduplicated.append(item)
    from twobyteasr.recognition.source_duplicates import remove_exact_source_copies
    merged = remove_exact_source_copies(deduplicated, record=legacy.record_run_event, stage="moss_chunks")
    payload["segments"] = _drop_redundant_cover_segments(merged, legacy)
    payload["chunk_summaries"] = chunk_summaries
    payload.pop("chunks", None)
    canonical = normalize_moss_result(payload, producer="moss_chunk_merger", consumer="moss_pipeline")
    legacy.record_run_event(
        "MOSS_NORMALIZED_SCHEMA",
        producer="moss_chunk_merger",
        consumer="moss_pipeline",
        shape=schema_shape(canonical),
        raw_chunks=len(chunks),
        flat_segments=len(canonical["segments"]),
        nested_lists=0,
    )
    legacy.record_run_event(
        "MOSS_SCHEMA_COUNTS",
        producer="moss_chunk_merger",
        consumer="moss_pipeline",
        raw_chunks=len(chunks),
        flat_segments=len(canonical["segments"]),
        nested_lists=0,
    )
    from twobyteasr.recognition.speaker_evidence import label_summary
    canonical.setdefault('metadata', {})['window_seams'] = joined.seams
    canonical['metadata']['speaker_stages'] = {
        'parsed_chunks': [label_summary(chunk.get('segments', [])) for chunk in chunks],
        'global_identities': label_summary(canonical['segments']),
    }
    return canonical


def _flatten_firered_stage5_result(value):
    """Convert the audited FireRed ASRResult exactly once at the Stage 5 boundary."""
    if value in (None, [], ()):
        return []
    if not isinstance(value, dict) or value.get("result_type") != "ASRResult":
        raise SchemaContractError(
            producer="firered_adapter",
            consumer="stage5_firered_token_boundary",
            received=value,
            expected_schema="ASRResult dict with flat segments",
        )
    return flatten_segment_tokens(
        value,
        producer="firered_adapter",
        consumer="stage5_firered_token_boundary",
    )


def transcribe_moss_global(media_path, shared_audio, legacy, cache_context, *, window_recovery=True):
    _parallel_cancel_poll()
    task_owner = get_runtime_context()
    # MOSS 转写必须在主进程预检 CUDA：子进程内报错只会显示为“MOSS 子进程失败”，
    # 无法给出明确原因。打包（frozen）运行没有进程内 torch——改用主运行环境
    # 的子进程探测（hardware._probe_torch_runtime），结果等价。
    # 2026-10-14：Apple 芯片 Mac 上 MOSS 在自己的运行库里用 Apple GPU（MPS），
    # 没有 CUDA 可查；设备与内存由 moss_worker 自己判断并给出明确原因。
    from twobyteasr.system.hardware import _apple_silicon_host
    if _apple_silicon_host():
        pass
    elif not getattr(sys, "frozen", False):
        try:
            import torch

            if not torch.cuda.is_available():
                raise RuntimeError(
                    "本机未检测到 NVIDIA CUDA GPU，无法运行 MOSS 转写——"
                    "生成字幕需要 CUDA 显卡（MOSS/FireRed/Qwen 均为 GPU 模型）。"
                )
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"MOSS CUDA 预检失败：{exc}") from exc
    else:
        from twobyteasr.system.hardware import ready_torch_probe

        probe = ready_torch_probe()
        if not probe.get("imported") or not probe.get("usable"):
            raise RuntimeError(
                "MOSS CUDA 预检失败：主运行环境 torch/CUDA 不可用"
                f"（imported={probe.get('imported')}, "
                f"error={probe.get('error') or probe.get('torch_error') or 'n/a'}）。"
                "MOSS/FireRed/Qwen 均为 GPU 模型，需要可用的 NVIDIA CUDA 显卡。"
            )
    from moss_worker import audio_fingerprint, INFERENCE_MODE, CACHE_VERSION
    paths = _script_paths(legacy)
    fingerprint = audio_fingerprint(shared_audio, legacy.AUDIO_SAMPLE_RATE)
    evidence = Path(cache_context["cache_dir"]) / "speaker-evidence"
    evidence.mkdir(parents=True, exist_ok=True)
    legacy.record_run_event("moss_full_context_preparing", inference_mode=INFERENCE_MODE,
        task_audio_duration=len(shared_audio) / legacy.AUDIO_SAMPLE_RATE,
        sample_rate=legacy.AUDIO_SAMPLE_RATE, sample_count=len(shared_audio),
        task_audio_fingerprint=fingerprint, cache_version=CACHE_VERSION)
    with tempfile.TemporaryDirectory(prefix="moss_bridge_") as temp_dir:
        job = _chunk_moss_audio(shared_audio, temp_dir, legacy)[0]
        output_path = os.path.join(temp_dir, "moss.json")
        command = [paths["moss_python"], "-I", paths["moss_worker"],
                   "--audio", job["audio"], "--sample-offset", str(job["sample_offset"]),
                   "--sample-count", str(job["sample_count"]), "--sample-rate", str(job["sample_rate"]),
                   "--output", output_path, "--model", MOSS_MODEL,
                   "--title", Path(media_path).stem, "--task-audio-fingerprint", fingerprint,
                   "--checkpoint-dir", str(evidence / ("moss-windows-" + fingerprint[:16])),
                   "--resume-output", str(evidence / 'moss-full-context-raw.json'),
                   "--recovery-request-budget", "24" if window_recovery else "0"]
        print(f"[MOSS LAUNCH full_context] worker={paths['moss_worker']} runtime={paths['moss_python']} samples={len(shared_audio)} @ {legacy.AUDIO_SAMPLE_RATE}Hz", flush=True)
        lines = []
        try:
            # Long tasks run several windows in this one worker (2026-10-13); the
            # no-progress guard still stops a stalled process after 15 minutes.
            timeout = max(MOSS_TIMEOUT_SECONDS, len(shared_audio) / legacy.AUDIO_SAMPLE_RATE * 1.5)
            code, lines = _run_streaming_worker(command, timeout)
            _parallel_cancel_poll()
            payload = _read_moss_worker_payload(output_path, code, lines, "MOSS 整段worker",
                                               recorder=legacy.record_run_event)
        except BaseException as exc:
            lines = getattr(exc, 'output_lines', lines)
            raise
        finally:
            # Diagnostics survive failure and temp-dir cleanup; never write subtitles here.
            if Path(output_path).is_file():
                raw = Path(output_path).read_text("utf8")
                (evidence / "moss-full-context-raw.json").write_text(raw, "utf8")
                try:
                    legacy.record_run_event("moss_full_context_execution", job_id=task_owner.job_id,
                                            **json.loads(raw).get("execution", {}))
                except (ValueError, TypeError):
                    pass
            (evidence / "moss-full-context-worker.log").write_text("\n".join(lines), "utf8")
    if get_runtime_context() is not task_owner:
        raise CancelledError('MOSS旧任务结果拒绝写入新任务。')
    payload = _normalize_moss_full_context(payload, shared_audio, legacy)
    _parallel_cancel_poll()
    from twobyteasr.recognition.speaker_evidence import save_speaker_evidence
    save_speaker_evidence(evidence, "moss-full-context-parsed", payload)
    return payload


def _normalize_moss_full_context(payload, shared_audio, legacy):
    from moss_worker import audio_fingerprint, INFERENCE_MODE, CACHE_VERSION
    _validate_moss_worker_payload(payload, producer="moss_worker", consumer="moss_full_context")
    chunks = payload["chunks"]
    execution = payload.get("execution", {})
    expected = audio_fingerprint(shared_audio, legacy.AUDIO_SAMPLE_RATE)
    if (payload.get("inference_mode") != INFERENCE_MODE or payload.get("cache_version") != CACHE_VERSION
        or execution.get("sample_count") != len(shared_audio)
        or execution.get("sample_rate") != legacy.AUDIO_SAMPLE_RATE
        or execution.get("task_audio_fingerprint") != expected):
        raise RuntimeError("MOSS完整输入/模式/时钟校验失败；拒绝不完整运输结果。")
    duration = len(shared_audio) / legacy.AUDIO_SAMPLE_RATE
    if len(chunks) != 1 or float(chunks[0].get("offset", -1)) != 0:
        return _normalize_moss_windows(payload, shared_audio, legacy, duration)
    rows = copy.deepcopy(chunks[0]["segments"])
    for row in rows:
        if not str(row.get("speaker", "")).strip():
            raise RuntimeError("MOSS原生标签缺失，拒绝伪造身份。")
        if float(row["start"]) < 0 or float(row["end"]) > duration + 1:
            execution["complete"] = False
            execution.setdefault("truncation_reasons", []).append("invalid_timestamp")
        row["start"] = max(0, float(row["start"]))
        row["end"] = min(duration, float(row["end"]))
    payload["segments"] = rows
    # No local relabeling, overlap ownership windows, cross-context ECAPA or dedup.
    canonical = normalize_moss_result(payload, producer="moss_full_context", consumer="moss_pipeline")
    canonical["provenance"]["normalization"] = "single_native_context_to_flat_segments"
    from twobyteasr.recognition.speaker_evidence import label_summary
    canonical["metadata"].update(inference_mode=INFERENCE_MODE, cache_version=CACHE_VERSION,
        raw_speaker_to_internal_speaker_id={row["speaker"]: row["speaker"] for row in rows},
        speaker_stages={"parsed_chunks": [label_summary(rows)], "global_identities": label_summary(rows)})
    if not execution.get("complete"):
        legacy.add_review_item(0, "主力转写不完整", "MOSS整段生成需要复核：" + ",".join(execution.get("truncation_reasons", [])), priority=3)
    legacy.record_run_event("moss_full_context_normalized", **execution,
                           speaker_distribution=label_summary(rows))
    return canonical


def _validate_moss_windows(chunks, execution, duration):
    """Windows the worker planned: from 0 s to the end, neighbours overlapping by exactly 20 s."""
    if execution.get("window_mode") != "context_windows" or len(chunks) < 2:
        raise RuntimeError("MOSS多段结果缺少分段计划回执；拒绝来历不明的分块结果。")
    previous_end = None
    for index, chunk in enumerate(chunks):
        offset, length = float(chunk.get("offset", -1)), float(chunk.get("duration", 0))
        if length <= MOSS_CHUNK_OVERLAP_SECONDS:
            raise RuntimeError(f"MOSS第 {index + 1} 段过短，拒绝拼接。")
        if index == 0 and abs(offset) > 1e-6:
            raise RuntimeError("MOSS分段没有从任务 0 秒开始。")
        if previous_end is not None and abs(previous_end - offset - MOSS_CHUNK_OVERLAP_SECONDS) > 0.01:
            raise RuntimeError(f"MOSS第 {index + 1} 段与前一段的重叠不是 {MOSS_CHUNK_OVERLAP_SECONDS:g} 秒，拒绝拼接。")
        previous_end = offset + length
    if abs(previous_end - duration) > 0.05:
        raise RuntimeError("MOSS分段没有覆盖到任务结尾。")


def _normalize_moss_windows(payload, shared_audio, legacy, duration):
    """Several context windows of one task, stitched by voiceprint (2026-10-13).

    Each window has its own native labels. ``_merge_moss_chunks`` keeps each
    window's half of the 20 s overlap and links labels by ECAPA voiceprint, then
    by the overlap's text; ``chunks`` stay in the payload so a cached result is
    stitched again the same way.
    """
    from moss_worker import INFERENCE_MODE, CACHE_VERSION
    from twobyteasr.recognition.speaker_evidence import label_summary
    chunks = payload["chunks"]
    execution = payload.get("execution", {})
    _validate_moss_windows(chunks, execution, duration)
    for chunk in chunks:
        for row in chunk["segments"]:
            if not str(row.get("speaker", "")).strip():
                raise RuntimeError("MOSS原生标签缺失，拒绝伪造身份。")
    merged = _merge_moss_chunks(copy.deepcopy(payload), duration, legacy, shared_audio)
    result = dict(payload, segments=merged["segments"], chunk_summaries=merged["chunk_summaries"])
    canonical = normalize_moss_result(result, producer="moss_full_context", consumer="moss_pipeline")
    canonical["provenance"]["normalization"] = "context_windows_voiceprint_stitched"
    mapping = {f"W{summary['chunk_id']}:{local}": global_label
               for summary in merged["chunk_summaries"] for local, global_label in summary["speaker_map"].items()}
    canonical["metadata"].update(inference_mode=INFERENCE_MODE, cache_version=CACHE_VERSION,
        raw_speaker_to_internal_speaker_id=mapping,
        speaker_stages={"parsed_chunks": [label_summary(chunk["segments"]) for chunk in chunks],
                        "global_identities": label_summary(canonical["segments"])},
        window_seams=merged["metadata"].get("window_seams", []))
    legacy.add_review_item(0, "长音频分段识别",
        f"音频约 {duration / 60:.0f} 分钟，超出本机单次识别容量，已分 {len(chunks)} 段识别；"
        "跨段的说话人由声纹拼接，请抽查同一人是否被分成两个编号或两人被合并。", priority=2)
    if not execution.get("complete"):
        legacy.add_review_item(0, "主力转写不完整", "MOSS分段生成需要复核：" + ",".join(execution.get("truncation_reasons", [])), priority=3)
    legacy.record_run_event("moss_windows_merged", windows=len(chunks),
        bounds=[[round(float(c["offset"]), 3), round(float(c["offset"]) + float(c["duration"]), 3)] for c in chunks],
        speaker_maps=[summary["speaker_map"] for summary in merged["chunk_summaries"]],
        speaker_voice_scores=[summary["speaker_voice_scores"] for summary in merged["chunk_summaries"]],
        speaker_distribution=label_summary(canonical["segments"]))
    legacy.record_run_event("moss_full_context_normalized", **execution,
                           speaker_distribution=label_summary(canonical["segments"]))
    return canonical


def _moss_cache_reuse_receipt(source_execution):
    """Separate cached artifact measurements from this task's actual calls."""
    receipt = copy.deepcopy(source_execution)
    receipt.update(cache_hit=True, worker_pids=[], worker_count=0,
        generation_attempts=0, application_chunk_count=0, retries=[],
        input_tokens=None, generated_tokens=None, attention_backend=None, dtype=None,
        elapsed_seconds=0.0, model_load_seconds=0.0,
        peak_allocated_gb=None, peak_reserved_gb=None,
        phase='cache_reuse', measurement_origin='source_execution',
        source_execution=copy.deepcopy(source_execution))
    return receipt


def _decode_moss_full_context_cache(payload, shared_audio, legacy):
    if not isinstance(payload, dict) or not payload.get('execution', {}).get('complete'):
        raise ValueError('MOSS缓存缺少完整整段结束回执。')
    try:
        return _normalize_moss_full_context(payload, shared_audio, legacy)
    except (RuntimeError, SchemaContractError) as exc:
        raise ValueError('MOSS缓存完整输入校验失败。') from exc


def _moss_stage_signature(paths):
    from moss_worker import INFERENCE_MODE, CACHE_VERSION, PROMPT_VERSION, GENERATION_POLICY
    worker = Path(paths["moss_worker"])
    root = worker.parent.parent if worker.parent.name == "workers" else worker.parent
    implementation = root / "third_party" / "MOSS-Transcribe-Diarize" / "moss_transcribe_diarize"
    from twobyteasr.runtime_paths import resolve_model_dir
    model_root = Path(resolve_model_dir("MOSS-Transcribe-Diarize"))
    def identity(path):
        return {**_path_signature(str(path)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None}
    return {"asr_result_schema_version": ASR_RESULT_SCHEMA_VERSION, "model": MOSS_MODEL,
            "worker": identity(worker), "inference_mode": INFERENCE_MODE, "cache_version": CACHE_VERSION,
            "prompt_version": PROMPT_VERSION, "generation_policy": GENERATION_POLICY,
            "implementation": {name: identity(implementation / name) for name in (
                "inference_utils.py", "processing_moss_transcribe_diarize.py", "modeling_moss_transcribe_diarize.py", "transcript_parser.py")},
            "model_config": {name: identity(model_root / name) for name in ("config.json", "generation_config.json", "processor_config.json")},
            "model_files": _path_signature(str(model_root)), "runtime": _path_signature(paths.get("moss_python", ""))}


def precompute_moss_batch_cache(media_paths, legacy):
    """Each media task now owns its full-context worker/cache and cancellation fence.

    Do not preload a multi-task block manifest before task audio/snapshots exist.
    Model features remain internally batched within each single generation.
    """
    return


def _cloud_hint_signature(runtime_context, legacy):
    try:
        from twobyteasr.providers.asr_api_process import cache_hint_signature
        return cache_hint_signature(dict(runtime_context.asr_endpoint_snapshot or {}),
                                    runtime_context.asr_settings_snapshot or legacy.RUNTIME_SETTINGS,
                                    getattr(runtime_context, "requested_language", None),
                                    expected_speakers=getattr(runtime_context, "expected_speakers", None))
    except Exception as exc:  # never let a hint signature block recognition
        return {"api_hints_v1": f"unavailable:{type(exc).__name__}"}


def _main_runtime_available():
    """True when the managed local model runtime (or a source interpreter) exists.

    A cloud-only install has none; optional local helpers then take their
    documented fallback instead of failing (2026-10-13).
    """
    try:
        from twobyteasr.system.runtime_registry import resolve_runtime_python
        python = resolve_runtime_python("main") or ('' if getattr(sys, 'frozen', False) else sys.executable)
    except Exception:
        return False
    return bool(python) and os.path.isfile(python)


def detect_firered_vad(audio, legacy, *, _owned_polling=False):
    paths = _script_paths(legacy)
    if not os.path.isdir(paths["firered_vad"]):
        raise RuntimeError("FireRedVAD 模型目录不存在。")
    from twobyteasr.model_integrity import verify_model_files

    verify_model_files("firered_vad", os.path.dirname(paths["firered_vad"]))
    # Frozen GUI 不带 torch 栈（spec excluded_modules），VAD 与 FireRedASR-AED
    # 同架构：在注册的 main runtime venv 子进程里跑，GUI 进程永不加载 VAD 模型。
    from twobyteasr.system.runtime_registry import resolve_runtime_python
    from twobyteasr.runtime_paths import detect_install_root

    python = resolve_runtime_python("main") or ('' if getattr(sys, 'frozen', False) else sys.executable)
    worker = detect_install_root() / "workers" / "firered_vad_worker.py"
    if not worker.is_file():
        worker = detect_install_root() / "firered_vad_worker.py"
    if not os.path.isfile(python) or not worker.is_file():
        raise RuntimeError(f"FireRedVAD worker 运行环境缺失: python={python}, worker={worker}")
    from twobyteasr.recognition.asr import _run_isolated_asr_worker
    from twobyteasr.system.processes import python_utf8_command
    from twobyteasr.recognition.vad import CHUNK_SECONDS, decode, quiet_gain_db

    # One piece of a film being read while it plays: a pause in it is not a quiet recording.
    gain = 0.0 if _owned_polling else quiet_gain_db(audio)
    with tempfile.TemporaryDirectory(prefix="firered_vad_") as temp_dir:
        wav_path = os.path.join(temp_dir, "audio.wav")
        legacy.write_pcm16_wav(wav_path, audio)
        output_path = os.path.join(temp_dir, "regions.json")
        payload = _run_isolated_asr_worker(python_utf8_command([python, '-I', '-u', str(worker),
            '--wav', wav_path, '--model-dir', paths['firered_vad'], '--output', output_path,
            '--chunk-seconds', str(CHUNK_SECONDS), *(['--gain-db', str(gain)] if gain else [])]), output_path,
            model_id='firered_vad', audio_input='bounded PCM WAV', model_path=paths['firered_vad'],
            entrypoint='firered_vad_worker.py', timeout_seconds=1800)
        regions = decode(payload)
    print(f"   [完成] FireRedVAD：{len(regions)} 个人声区间。")
    return regions



def detect_lightweight_vad(audio, legacy):
    """Dependency-free energy VAD for non-MOSS and online/CPU combinations.

    It is intentionally conservative: its job is only to avoid sending long
    silence to a selected ASR engine. MOSS keeps using FireRedVAD because its
    speaker/tail safety checks need the stronger independent boundary signal.
    """
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    sample_rate = int(legacy.AUDIO_SAMPLE_RATE)
    if samples.size < max(1, sample_rate // 10):
        raise RuntimeError("音频过短，无法检测有效语音。")
    frame = max(1, int(round(sample_rate * 0.030)))
    hop = max(1, int(round(sample_rate * 0.010)))
    from twobyteasr.recognition.vad import bounded_rms
    from twobyteasr.recognition.asr import _raise_if_queue_cancelled
    rms = bounded_rms(samples, frame, hop, check=_raise_if_queue_cancelled)
    peak = float(np.max(rms))
    floor = float(np.percentile(rms, 30))
    threshold = max(1e-4, floor * 2.2, peak * 0.025)
    active = rms >= threshold
    if not np.any(active):
        from twobyteasr.recognition.transcript_delivery import NoSpeechDetected
        raise NoSpeechDetected("轻量静音检测没有发现有效语音。")

    pad_frames = max(1, int(round(0.18 / (hop / sample_rate))))
    active_indices = np.flatnonzero(active)
    padded = np.zeros_like(active, dtype=bool)
    for index in active_indices:
        padded[max(0, index - pad_frames): min(len(padded), index + pad_frames + 1)] = True

    regions = []
    start = None
    for index, is_active in enumerate(np.append(padded, False)):
        if is_active and start is None:
            start = index
        elif not is_active and start is not None:
            begin = start * hop / sample_rate
            end = min(samples.size / sample_rate, (index * hop + frame) / sample_rate)
            if end - begin >= 0.18:
                if regions and begin - regions[-1]["end"] <= 0.30:
                    regions[-1]["end"] = end
                else:
                    regions.append({"start": begin, "end": end})
            start = None
    if not regions:
        raise RuntimeError("轻量静音检测没有形成可用语音区间。")
    print(f"   [完成] 轻量静音检测：{len(regions)} 个人声区间（无需 FireRedVAD）。")
    return [dict(region, detector='energy_vad') for region in regions]


def _time_overlap(left_start, left_end, right_start, right_end):
    return max(0.0, min(left_end, right_end) - max(left_start, right_start))


def _distributed_words(text, start, end, confidence, legacy):
    chars = list(legacy.content_only(text))
    if not chars:
        return []
    duration = max(0.01, end - start)
    return [
        legacy.WordUnit(
            start + duration * index / len(chars),
            start + duration * (index + 1) / len(chars),
            char,
            confidence,
        )
        for index, char in enumerate(chars)
    ]



def _load_host_encoder(legacy):
    paths = _script_paths(legacy)
    model_dir = paths["speaker_embedding"]
    if not os.path.isfile(os.path.join(model_dir, "embedding_model.ckpt")):
        raise RuntimeError("缺少 ECAPA 声纹模型")
    import warnings

    import torchaudio

    if not hasattr(torchaudio, "list_audio_backends"):
        torchaudio.list_audio_backends = lambda: ["soundfile"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy

        encoder = EncoderClassifier.from_hparams(
            source=model_dir,
            savedir=model_dir,
            overrides={"pretrained_path": model_dir},
            local_strategy=LocalStrategy.NO_LINK,
            run_opts={"device": "cpu"},
        )
    return encoder


def apply_registered_host_voiceprints(
    moss_segments,
    host_speakers,
    shared_audio,
    legacy,
    candidate_speakers=None,
    runtime_context=None,
):
    """Map every credible MOSS label onto enrolled hosts before final filtering."""
    fallback_hosts = list(host_speakers)
    candidate_speakers = list(candidate_speakers or host_speakers)
    if shared_audio is None or not host_speakers:
        return host_speakers, moss_segments
    load_registry = getattr(legacy, "load_host_voiceprint_registry", None)
    if load_registry is None:
        return host_speakers, moss_segments
    registry = load_registry()
    enrolled = list(registry.get("hosts") or [])
    if len(enrolled) < 1:
        print("   [主播声纹] 未找到已注册原型，继续用 MOSS 自动标签。")
        return host_speakers, moss_segments

    import numpy as np

    # 不做整轨 asarray：shared_audio 可能是 mmap 或非 float32 数组，
    # 整轨转换会在长素材上物化全量副本；按说话人切片后再转换，峰值受
    # SPEAKER_EMBEDDING_MAX_AUDIO_SECONDS 约束。
    sample_rate = int(getattr(legacy, "AUDIO_SAMPLE_RATE", 16000))
    max_seconds = float(SPEAKER_EMBEDDING_MAX_AUDIO_SECONDS)

    def speaker_signal(speaker):
        rows = [
            item
            for item in moss_segments
            if str(item.get("speaker") or "S00") == speaker
        ]
        if not rows:
            return None
        rows.sort(key=lambda item: float(item["end"]) - float(item["start"]), reverse=True)
        chunks = []
        total = 0.0
        for row in rows:
            start = max(0.0, float(row["start"]))
            end = max(start + 0.05, float(row["end"]))
            a = int(start * sample_rate)
            b = min(len(shared_audio), int(end * sample_rate))
            if b - a < int(0.35 * sample_rate):
                continue
            piece = np.asarray(shared_audio[a:b], dtype=np.float32)
            chunks.append(piece)
            total += (b - a) / sample_rate
            if total >= max_seconds:
                break
        if not chunks:
            return None
        signal = np.concatenate(chunks)
        if len(signal) > int(max_seconds * sample_rate):
            signal = signal[: int(max_seconds * sample_rate)]
        return signal

    signals = []
    live_hosts = []
    for speaker in candidate_speakers:
        segment_count = sum(
            str(item.get("speaker") or "S00") == speaker
            for item in moss_segments
        )
        if segment_count < REGISTERED_HOST_MIN_SEGMENTS:
            continue
        signal = speaker_signal(speaker)
        if signal is None:
            continue
        signals.append(signal)
        live_hosts.append(speaker)
    if not signals:
        print("   [主播声纹] 当前素材无法提取稳定主播片段，跳过注册匹配。")
        return host_speakers, moss_segments

    try:
        encoder = _load_host_encoder(legacy)
        live_matrix = _encode_speaker_signals(encoder, signals)
    except Exception as exc:
        print(f"   [主播声纹] ECAPA 不可用，跳过注册匹配：{exc}")
        return host_speakers, moss_segments
    finally:
        gc.collect()

    proto = np.asarray([item["embedding"] for item in enrolled], dtype=np.float32)
    norms = np.linalg.norm(proto, axis=1, keepdims=True)
    norms = np.maximum(norms, 1e-8)
    proto = proto / norms

    assignment = {}
    rejected = {}
    for live_index, speaker in enumerate(live_hosts):
        scores = np.asarray(live_matrix[live_index] @ proto.T, dtype=np.float32)
        ranking = np.argsort(scores)[::-1]
        proto_index = int(ranking[0])
        score = float(scores[proto_index])
        second_score = float(scores[int(ranking[1])]) if len(ranking) > 1 else -1.0
        margin = score - second_score if len(ranking) > 1 else 1.0
        if score < REGISTERED_HOST_MIN_SIMILARITY or margin < REGISTERED_HOST_MIN_MARGIN:
            rejected[speaker] = {
                "score": round(score, 3),
                "margin": round(margin, 3),
            }
            continue
        host = enrolled[proto_index]
        label = str(host.get("label") or "").strip() or f"S{len(assignment)+1:02d}"
        assignment[speaker] = {
            "label": label,
            "name": str(host.get("name") or host.get("id") or label),
            "score": round(score, 3),
            "margin": round(margin, 3),
        }
    if not assignment:
        print("   [主播声纹] 注册原型未命中足够相似度，保留 MOSS 标签。")
        return host_speakers, moss_segments

    # A confident enrolled match can rename a raw MOSS label onto a label that is
    # already used by another, lower-confidence speaker (for example raw S02 is
    # confidently 主播A/S01 while raw S01 is the second, stable host).  Keeping
    # the rejected raw label unchanged would then merge both people into S01 and
    # silently remove the second speaker track.  Preserve every speaker already
    # selected by the host filter, but leave low-confidence fallbacks anonymous.
    label_order = []
    for host in enrolled:
        label = str(host.get("label") or "").strip()
        if label and label not in label_order:
            label_order.append(label)
    used_labels = {info["label"] for info in assignment.values()}
    requested = int(
        (
            runtime_context.expected_speakers
            if runtime_context is not None
            else getattr(legacy, "RUNTIME_EXPECTED_SPEAKERS", 0)
        )
        or 0
    )
    # 自动模式必须保留主播筛选阶段已经确认的未注册主播。过去这里按
    # “已注册声纹数”截断，注册两人后第三位未注册主播会再次被静默丢掉。
    target_count = requested or min(
        MOSS_AUTO_MAX_HOST_SPEAKERS,
        len(fallback_hosts),
    )
    fallback_assignment = {}
    for speaker in fallback_hosts:
        if speaker in assignment or len(used_labels) >= target_count:
            continue
        available = next((label for label in label_order if label not in used_labels), "")
        if not available:
            available = speaker if speaker not in used_labels else ""
        if not available:
            continue
        fallback_assignment[speaker] = {
            "label": available,
            "score": rejected.get(speaker, {}).get("score"),
            "margin": rejected.get(speaker, {}).get("margin"),
        }
        used_labels.add(available)

    for item in moss_segments:
        speaker = str(item.get("speaker") or "S00")
        mapped = assignment.get(speaker) or fallback_assignment.get(speaker)
        if not mapped:
            continue
        item["speaker_raw"] = speaker
        item["speaker"] = mapped["label"]
        if mapped.get("name"):
            item["speaker_host_name"] = mapped["name"]
            item["speaker_host_score"] = mapped["score"]
        else:
            item["speaker_voiceprint_fallback"] = True

    new_hosts = []
    seen = set()
    for label in label_order:
        if any(
            v["label"] == label
            for v in (*assignment.values(), *fallback_assignment.values())
        ) and label not in seen:
            new_hosts.append(label)
            seen.add(label)
    if len(new_hosts) < target_count:
        for speaker in fallback_hosts:
            label = (
                assignment.get(speaker, {}).get("label")
                or fallback_assignment.get(speaker, {}).get("label")
                or speaker
            )
            if label not in seen:
                new_hosts.append(label)
                seen.add(label)
            if len(new_hosts) >= target_count:
                break
    detail = "，".join(
        f"{info['label']}={info['name']}({info['score']:.3f},余量{info['margin']:.3f}<-{src})"
        for src, info in assignment.items()
    )
    print(f"   [主播声纹] 注册匹配：{detail}")
    if fallback_assignment:
        fallback_detail = "，".join(
            f"{source}->{info['label']}"
            for source, info in fallback_assignment.items()
        )
        print(
            "   [主播声纹] 低置信稳定主播仅保留分轨、不实名："
            f"{fallback_detail}"
        )
    recorder = getattr(legacy, "record_run_event", None)
    if callable(recorder):
        recorder(
            "host_voiceprint_mapping",
            assignments=assignment,
            rejected=rejected,
            fallback_assignments=fallback_assignment,
            host_labels=new_hosts,
        )
    return new_hosts or host_speakers, moss_segments


def select_host_speakers(
    moss_segments,
    audio_seconds,
    legacy,
    runtime_context=None,
    label_source="MOSS",
):
    from twobyteasr.recognition.speech_coverage import recovery_speaker
    moss_segments = [row for row in moss_segments if not recovery_speaker(row.get('speaker'))]
    speakers = sorted({str(item.get("speaker") or "S00") for item in moss_segments})
    requested = int(
        (
            runtime_context.expected_speakers
            if runtime_context is not None
            else getattr(legacy, "RUNTIME_EXPECTED_SPEAKERS", 0)
        )
        or 0
    )
    max_hosts = requested or MOSS_AUTO_MAX_HOST_SPEAKERS
    if not requested and len(speakers) <= 2:
        # 1/2 人素材保留原来的快速路径。达到三位时即使是短素材也按
        # 发言量排序并受自动人数上限约束，避免短片中的一次性角色声
        # 绕过筛选，同时让稳定的第三主播正常进入分轨。
        return speakers

    bin_seconds = 60.0
    stats = {}
    for speaker in speakers:
        rows = [item for item in moss_segments if str(item.get("speaker") or "S00") == speaker]
        first = min(float(item["start"]) for item in rows)
        last = max(float(item["end"]) for item in rows)
        active_bins = {
            int(float(item["start"]) // bin_seconds)
            for item in rows
        }
        stats[speaker] = {
            "count": len(rows),
            "span_ratio": max(0.0, last - first) / max(1.0, audio_seconds),
            "bins": len(active_bins),
            "chars": sum(len(legacy.content_only(item.get("text", ""))) for item in rows),
        }
    max_bins = max(item["bins"] for item in stats.values())
    for speaker, item in stats.items():
        print(f"   [说话人候选] raw_label={speaker} label_source={label_source} timeline_span_ratio={item['span_ratio']:.4f} "
              f"candidate_min_span_ratio={MOSS_HOST_MIN_SPAN_RATIO:.2f} identity_confirmed=false")
    max_count = max(item["count"] for item in stats.values())
    eligible = [
        speaker
        for speaker, item in stats.items()
        if item["span_ratio"] >= MOSS_HOST_MIN_SPAN_RATIO
        and item["bins"] >= max(2, math.ceil(max_bins * MOSS_HOST_MIN_ACTIVE_BIN_RATIO))
        and item["count"] >= max(3, math.ceil(max_count * 0.45))
    ]
    ranked = sorted(
        # 用户明确指定人数时，从全部 MOSS 标签中选足人数；自动模式才
        # 使用持续度门槛过滤节目/角色声。
        speakers if requested else (eligible or speakers),
        key=lambda speaker: (
            stats[speaker]["bins"],
            stats[speaker]["span_ratio"],
            stats[speaker]["count"],
            stats[speaker]["chars"],
        ),
        reverse=True,
    )
    selected = ranked[:max_hosts]
    from twobyteasr.recognition.speaker_recovery import candidate_snapshot, confirmation_message
    inventory = candidate_snapshot(moss_segments, selected, requested)
    if inventory["needs_confirmation"]:
        legacy.add_review_item(
            0.0, "说话人需要确认",
            confirmation_message(inventory),
            priority=3,
        )
    detail = "，".join(
        f"{speaker}(跨{stats[speaker]['bins']}分钟窗/{stats[speaker]['span_ratio']:.0%})"
        for speaker in selected
    )
    source = "用户指定人数" if requested else "自动筛选"
    print(f"   [主播筛选] {source}，暂用 {detail}；未选标签保存在工程候选中，不自动认定为节目/角色声。")
    if requested and len(selected) < requested:
        legacy.add_review_item(
            0.0,
            "主播人数不足",
            f"预计 {requested} 位主播，但 {label_source} 只形成 {len(selected)} 个可用匿名标签",
            priority=3,
        )
        print(
            f"   [警告] 预计 {requested} 位主播，但只找到 {len(selected)} 位；"
            "不会复制或伪造第二条轨道。"
        )
    return selected


_NON_SPEECH_ONLY_RE = re.compile(
    r"^\s*(?:[\[【（(].{0,16}(?:音乐|音效|掌声|笑声|环境音|噪声|music|sfx).{0,16}[\]】）)]|"
    r"(?:音乐|音效|掌声|笑声|环境音|噪声|music|sfx))\s*$",
    re.IGNORECASE,
)


def _dialogue_coverage_mode(runtime_context, legacy):
    mode = str(
        getattr(runtime_context, "dialogue_coverage_mode", "")
        if runtime_context is not None
        else getattr(legacy, "RUNTIME_DIALOGUE_COVERAGE_MODE", "all_dialogue")
    ).strip()
    return mode if mode in {"all_dialogue", "host_priority", "host_only"} else "all_dialogue"


def _speech_label_only(text, legacy):
    """「音乐」「(笑声)」 and empty rows: a description, not something somebody said."""
    return not legacy.content_only(text) or bool(_NON_SPEECH_ONLY_RE.fullmatch(str(text or "")))


def _firered_token_window(tokens, start, end, *, bounded=False):
    """Return a neighbourhood search window, not a matched acoustic interval.

    Neighbouring tokens can belong to another speaker. Their pooled confidence
    does not verify either clipped endpoint or simultaneous speech.
    """
    nearby = [t for t in tokens if t["end"] > t["start"]] if bounded else [
        token for token in (tokens or [])
        if float(token.get("end", 0.0)) >= float(start) - MOSS_SPEAKER_PAD_SECONDS
        and float(token.get("start", 0.0)) <= float(end) + MOSS_SPEAKER_PAD_SECONDS
        and float(token.get("end", 0.0)) > float(token.get("start", 0.0))
    ]
    if not nearby:
        return None
    tolerance = float(FIRERED_EFFECTIVE_TOKEN_OUTSIDE_TOLERANCE_SECONDS)
    window_start = max(float(start) - tolerance, min(float(item["start"]) for item in nearby))
    window_end = min(float(end) + tolerance, max(float(item["end"]) for item in nearby))
    confidences = []
    for item in nearby:
        try:
            value = float(item.get("confidence"))
        except (TypeError, ValueError):
            continue
        if 0.0 <= value <= 1.0:
            confidences.append(value)
    return {
        "start": max(0.0, window_start),
        "end": max(max(0.0, window_start) + 0.01, window_end),
        "confidence": sum(confidences) / len(confidences) if confidences else 0.0,
        "token_count": len(nearby),
        "kind": "bounded_search_window",
        "independent_acoustic": False,
        "neighbourhood_seconds": float(MOSS_SPEAKER_PAD_SECONDS),
        "clipping_seconds": tolerance,
    }


def build_moss_host_primary_segments(
    moss_payload,
    firered_tokens,
    speech_regions,
    audio_seconds,
    legacy,
    shared_audio=None,
    runtime_context=None,
):
    """MOSS 主播文本和时间作为骨架；FireRed 只提供独立文字证据，不再接管时间。"""
    try:
        legacy.record_run_event(
            "STAGE5_INPUT_SCHEMA",
            producer="moss_pipeline+firered_adapter",
            consumer="build_moss_host_primary_segments",
            moss_shape=schema_shape(moss_payload),
            firered_shape=schema_shape(firered_tokens),
            expected_schema="MOSS ASRResult + Sequence[ASRSegment]",
        )
    except Exception:
        pass
    moss_payload = validate_canonical_result(
        moss_payload,
        producer="moss_pipeline",
        consumer="build_moss_host_primary_segments",
        allow_empty=False,
    )
    firered_tokens = validate_flat_segments(
        firered_tokens,
        producer="stage5_firered_token_boundary",
        consumer="build_moss_host_primary_segments",
    )
    # 旧缓存也可能来自尚未做覆盖式去重的分块版本，因此主稿入口再做一次幂等清理。
    from twobyteasr.recognition.source_duplicates import remove_exact_source_copies
    moss_segments = remove_exact_source_copies(list(moss_payload.get("segments", [])),
        record=legacy.record_run_event, stage="moss_host_assembly")
    moss_segments = _drop_redundant_cover_segments(moss_segments, legacy)
    moss_payload["segments"] = moss_segments
    from twobyteasr.recognition.speech_coverage import checkpoint as coverage_checkpoint, recovery_speaker
    coverage_state = getattr(runtime_context, 'speech_coverage', {})
    if coverage_state:
        coverage_checkpoint(coverage_state, 'deduplication', moss_segments)
    from twobyteasr.recognition.speaker_evidence import label_summary
    speaker_stages = moss_payload.setdefault("metadata", {}).setdefault("speaker_stages", {})
    speaker_stages["before_host_filter"] = label_summary(moss_segments)
    host_speakers = select_host_speakers(
        moss_segments,
        audio_seconds,
        legacy,
        runtime_context=runtime_context,
    )
    all_speakers = sorted(
        {str(item.get("speaker") or "S00") for item in moss_segments}
    )
    host_speakers, moss_segments = apply_registered_host_voiceprints(
        moss_segments,
        host_speakers,
        shared_audio,
        legacy,
        candidate_speakers=all_speakers,
        runtime_context=runtime_context,
    )
    moss_payload["segments"] = moss_segments
    moss_payload["host_speakers"] = host_speakers
    speaker_stages["after_registered_identity"] = label_summary(moss_segments)
    speaker_stages["selected_hosts"] = {"labels": list(host_speakers)}
    identities = {}
    for row in moss_segments:
        raw_label = str(row.get('speaker_raw') or row['speaker'])
        identities[raw_label] = str(row['speaker'])
    moss_payload['metadata']['raw_speaker_to_internal_speaker_id'] = identities
    legacy.record_run_event('moss_identity_mapping', raw_speaker_to_internal_speaker_id=identities)
    all_speakers = sorted(
        {str(item.get("speaker") or "S00") for item in moss_segments}
    )
    coverage_mode = _dialogue_coverage_mode(runtime_context, legacy)
    included_speakers = (
        set(host_speakers)
        if coverage_mode == "host_only"
        else set(all_speakers)
    )
    included_speakers.update(s for s in all_speakers if recovery_speaker(s))
    excluded_ranges = [(row['start'], row['end']) for row in moss_segments
                       if row['speaker'] not in included_speakers] if coverage_mode == 'host_only' else []
    if coverage_state:
        coverage_state.setdefault('excluded_ranges', []).extend([list(r) for r in excluded_ranges])
        coverage_checkpoint(coverage_state, 'speaker_filter',
                            [row for row in moss_segments if row['speaker'] in included_speakers], excluded=excluded_ranges)
    _rescue_transient_host_segments(
        moss_segments,
        host_speakers,
        shared_audio,
        legacy,
    )
    filtered_labels = {}
    for item in moss_segments:
        speaker = str(item.get("speaker") or "S00")
        if speaker in host_speakers:
            continue
        summary = filtered_labels.setdefault(speaker, {"segments": 0, "seconds": 0.0})
        summary["segments"] += 1
        summary["seconds"] += max(0.0, float(item["end"]) - float(item["start"]))
    for summary in filtered_labels.values():
        summary["seconds"] = round(summary["seconds"], 3)
    legacy.record_run_event(
        "host_filter_summary",
        dialogue_coverage_mode=coverage_mode,
        host_labels=list(host_speakers),
        filtered_labels=filtered_labels,
    )
    from twobyteasr.recognition.alternate_match import alignment_cleaner, alternate_matcher, cached_text
    clean = alignment_cleaner(legacy)
    content = cached_text(legacy.content_only)
    match = alternate_matcher(legacy)
    tokens = []
    for token in firered_tokens:
        text = clean(token.get("text", ""))
        if not content(text):
            continue
        # validate_flat_segments already supplied private normalized dictionaries.
        token["text"] = text
        token["confidence"] = float(token.get("confidence", .75))
        tokens.append(token)
    # Forced-aligner tokens are this transcript's own words placed in time:
    # timing evidence only, never an independent second opinion on the text.
    aligner_mode = bool(tokens) and all(str(token.get("source") or "") == "qwen-forced-aligner" for token in tokens)
    from twobyteasr.recognition.word_ownership import aligned_tokens, alignment_index, alignment_window
    aligned_by_key = alignment_index(tokens) if aligner_mode else {}
    from twobyteasr.subtitle_rules.language_rules import JA as _JA, japanese_display_source
    from twobyteasr.forced_alignment import segment_alignment_key
    japanese = getattr(runtime_context, "task_language", "") == _JA
    result = []
    token_index = None if aligner_mode else TimeWindowIndex(tokens)
    region_index = TimeWindowIndex(speech_regions)
    speaker_index = TimeWindowIndex(moss_segments)
    retained_native_rows = []
    from twobyteasr.recognition.voice_evidence import KEPT_UNCONFIRMED, judge_line, nothing_to_hear, record_lines
    dropped, unconfirmed = [], []
    unchecked_other = []
    from types import SimpleNamespace
    for index, moss in enumerate(moss_segments):
        speaker = str(moss.get("speaker") or "S00")
        if speaker not in included_speakers:
            continue
        start = max(0.0, float(moss["start"]))
        end = max(start + 0.01, float(moss["end"]))
        raw_moss_text = str(moss.get("text", "") or "")
        moss_text = clean(japanese_display_source(raw_moss_text)) if japanese else raw_moss_text.strip()
        if not content(moss_text):
            continue
        speech_overlap = sum(
            _time_overlap(start, end, float(region["start"]), float(region["end"]))
            for region in region_index.candidates(start, end)
        )
        if _speech_label_only(moss_text, legacy):
            dropped.append((start, end, moss_text, "not_speech"))
            continue

        aligned_window = None
        if aligner_mode:
            key = segment_alignment_key(moss.get("speaker"), moss["start"], moss["end"])
            own = aligned_tokens(aligned_by_key, key, raw_moss_text)
            nearby_tokens = own
            raw_firered, firered_candidate, firered_similarity, firered_window = "", "", 0.0, None
            if own:
                aligned_window = alignment_window(key, own)
        else:
            low, high = start - MOSS_SPEAKER_PAD_SECONDS, end + MOSS_SPEAKER_PAD_SECONDS
            nearby_tokens = [t for t in token_index.candidates(low, high)
                             if t["end"] >= low and t["start"] <= high]
            raw_firered = clean(
                "".join(token["text"] for token in nearby_tokens)
            )
            firered_candidate, firered_similarity = match(
                moss_text, raw_firered
            )
            if firered_similarity < 0.42:
                firered_candidate = ""
            firered_window = (
                _firered_token_window(nearby_tokens, start, end, bounded=True)
                if firered_candidate
                else None
            )
        keep, voice_basis = judge_line(
            moss, voice_seconds=speech_overlap, duration=end - start, support=firered_similarity,
            silent=nothing_to_hear(shared_audio, start, end),
        )
        if not keep:
            dropped.append((start, end, moss_text, voice_basis))
            continue
        if (
            coverage_mode == "host_priority"
            and speaker not in host_speakers
            and not recovery_speaker(speaker)
            and firered_similarity < 0.64
        ):
            # FireRed writing other words here speaks against the line; FireRed
            # writing nothing is no evidence, like a FireRed that did not run.
            if aligner_mode or content(raw_firered):
                dropped.append((start, end, moss_text, "other_speaker_heard_differently"))
                continue
            # FireRed did not run: nothing to check against, keep (see
            # apply_alternate_dialogue_coverage). Aligner tasks keep their
            # own Qwen-supported restore of other roles.
            unchecked_other.append(SimpleNamespace(start=start, speaker=speaker, text=moss_text))
        confidence = 0.78 if firered_similarity >= 0.78 else (0.64 if firered_similarity >= 0.55 else 0.50)
        if aligner_mode or not tokens:
            # No second recognizer text here (the aligner reuses this text, or
            # FireRed did not run): a neutral baseline; the review decides
            # real disputes.
            confidence = 0.64
        overlap_conflict = any(
            str(other.get("speaker") or "S00") != speaker
            and _time_overlap(start, end, float(other["start"]), float(other["end"]))
            >= MOSS_OVERLAP_CONFLICT_SECONDS
            for other in speaker_index.candidates(start, end)
        )
        rescued_from = str(moss.get("speaker_rescued_from") or "")
        segment = legacy.SpeechSegment(
            segment_id=0,
            start=start,
            end=max(end, start + legacy.MIN_SUBTITLE_SECONDS),
            text=moss_text,
            confidence=confidence,
            words=_distributed_words(moss_text, start, end, confidence, legacy),
            speaker=speaker,
            moss_text=moss_text,
            moss_context=moss_text,
            alternate_text=firered_candidate,
            alternate_context=raw_firered,
            overlapping_speaker_conflict=overlap_conflict,
            timing_locked=overlap_conflict,
            firered_text=firered_candidate,
            firered_start=(firered_window["start"] if firered_window else 0.0),
            firered_end=(firered_window["end"] if firered_window else 0.0),
            firered_alignment_confidence=(
                firered_window["confidence"] if firered_window else 0.0
            ),
            primary_source=(
                "moss-host-rescued" if rescued_from
                else "moss-host" if speaker in host_speakers
                else "moss-dialogue"
            ),
            reference_consensus=firered_similarity,
        )
        if firered_window:
            segment.caption_arbitration = dict(segment.caption_arbitration or {}, timing_evidence=dict(firered_window))
        if aligned_window:
            segment.caption_arbitration = dict(segment.caption_arbitration or {},
                                               forced_alignment_window=dict(aligned_window))
        segment.caption_arbitration['word_timing'] = {'basis': 'uniform_display_estimate', 'source': 'moss_sentence_bounds'}
        if voice_basis != "voice":
            segment.caption_arbitration['voice_evidence'] = voice_basis
        if voice_basis == KEPT_UNCONFIRMED:
            unconfirmed.append(segment)
        if overlap_conflict:
            legacy.add_review_item(
                start,
                "说话人重叠",
                "主播与节目/角色声重叠，保留 MOSS 主播稿并冻结跨说话人替换",
                moss_text,
                priority=3,
            )
        if rescued_from:
            legacy.add_review_item(
                start,
                "临时说话人找回",
                f"MOSS {rescued_from} 仅短暂出现；ECAPA 以 "
                f"{float(moss.get('speaker_rescue_score', 0.0)):.3f} 分、"
                f"{float(moss.get('speaker_rescue_margin', 0.0)):.3f} 差值认领为 {speaker}",
                moss_text,
                priority=2,
            )
        result.append(segment)
        retained_native_rows.append(moss)

    if coverage_state:
        coverage_checkpoint(coverage_state, 'speaker_filter', retained_native_rows, excluded=excluded_ranges)
        coverage_checkpoint(coverage_state, 'alignment', result)
    result.sort(key=lambda segment: (segment.start, segment.end))
    for segment_id, segment in enumerate(result, 1):
        segment.segment_id = segment_id
    if not result:
        raise RuntimeError("MOSS 没有筛出可用的主播字幕。")
    covered = TimeWindowIndex([dict(start=s.start - 0.2, end=s.end + 0.2) for s in result])
    outside = sum(not covered.contains_point((t["start"] + t["end"]) / 2) for t in tokens)
    print(
        f"   [完成] MOSS 对白主稿：{len(result)} 段；覆盖模式 {coverage_mode}；"
        f"未再补入 {outside} "
        + ("个段外对齐时间片（属于未选说话人）。" if aligner_mode else "个段外 FireRed 字词。")
    )
    if dropped:
        print(f"   [对白筛选] {len(dropped)} 个 MOSS 段没有留下（原文和原因记在处理记录里）。")
    if unconfirmed:
        print(f"   [对白筛选] {len(unconfirmed)} 句语音检测没听到人声，文字保留并列入待核对。")
    record_lines(legacy, dropped, unconfirmed, stage="moss_host_assembly", source="moss")
    if unchecked_other:
        _note_unchecked_other_speakers(unchecked_other, legacy)
    return result


def attach_qwen_review_evidence(segments, qwen_chunks, legacy):
    """保留 Qwen 原始时间窗，并允许它与 MOSS 形成独立共识。"""
    if not legacy.USE_QWEN_ASR_REFERENCE:
        # 纵深防御：即使上游漏了短路，关闭开关时也绝不附着 Qwen 证据。
        return segments
    from twobyteasr.recognition.alternate_match import alignment_cleaner, alternate_matcher, cached_text
    clean = alignment_cleaner(legacy)
    content = cached_text(legacy.content_only)
    match = alternate_matcher(legacy)
    accepted = 0
    from twobyteasr.subtitle_rules.language_rules import is_japanese
    from twobyteasr.recognition.reference_projection import project_reference_windows
    projected = project_reference_windows(segments,qwen_chunks) if is_japanese() else None
    windows = TimeWindowIndex(qwen_chunks or [])
    pad = legacy.QWEN_ASR_TEXT_ALIGNMENT_PAD_SECONDS if qwen_chunks else 0
    for segment in segments:
        contexts = []
        matched_chunks = []
        for chunk in windows.candidates(segment.start - pad, segment.end + pad):
            if (
                float(chunk["end"]) < segment.start - legacy.QWEN_ASR_TEXT_ALIGNMENT_PAD_SECONDS
                or float(chunk["start"]) > segment.end + legacy.QWEN_ASR_TEXT_ALIGNMENT_PAD_SECONDS
            ):
                continue
            text = clean(chunk.get("text", ""))
            if content(text):
                contexts.append(text)
                matched_chunks.append(chunk)
        raw_context = clean(" ".join(contexts))
        segment.qwen_asr_context = raw_context
        if not raw_context:
            continue

        from twobyteasr.recognition.model_execution import review_model_id
        model = review_model_id(getattr(legacy, "QWEN_ASR_BACKEND", "local"))
        if model == 'api':
            model = 'asr-api:' + str(getattr(legacy, 'QWEN_ASR_API_MODEL', '') or 'unrecorded')
        decision = dict(segment.caption_arbitration or {})
        coverage = dict(decision.get("source_coverage") or {})
        coverage[model] = [dict(start_ms=round(float(chunk['start']) * 1000),
            end_ms=round(float(chunk['end']) * 1000), text=str(chunk.get('text') or ''),
            generation=copy.deepcopy(chunk.get('generation') or {}), source_window_id=chunk.get('source_window_id'),
            confidence=chunk.get('confidence'), coverage_basis='observed_model_window')
            for chunk in matched_chunks]
        decision['source_coverage'] = coverage
        segment.caption_arbitration = decision

        if projected is not None:
            mapping=projected[segment.segment_id]
            decision['independent_reference_mapping']=mapping
            segment.qwen_asr_text=mapping['text']
            segment.qwen_confidence=0.0
            segment.qwen_confidence_available=False
            accepted+=bool(mapping['text'])
            continue

        primary_candidate, primary_score = match(
            segment.text, raw_context
        )
        if segment.moss_text == segment.text:
            moss_candidate, moss_score = primary_candidate, primary_score
        else:
            moss_candidate, moss_score = match(segment.moss_text, raw_context)
        moss_supported = (
            moss_candidate
            and moss_score >= 0.72
            and legacy.asr_consensus_similarity(segment.moss_text, moss_candidate) >= 0.72
        )
        # 若 Qwen 的原始窗完整支持 MOSS（尤其补回 FireRed 漏掉的句首/句尾），
        # 优先保留这份独立候选；不能总裁成最像 FireRed 的等长文本。
        chunk_confidences = []
        for chunk in matched_chunks:
            try:
                confidence = float(chunk.get("confidence"))
            except (TypeError, ValueError):
                continue
            if 0.0 <= confidence <= 1.0:
                chunk_confidences.append(confidence)
        qwen_confidence = (
            sum(chunk_confidences) / len(chunk_confidences)
            if chunk_confidences
            else 0.0
        )
        if moss_supported and (
            moss_score >= primary_score + 0.02
            or len(content(moss_candidate))
            > len(content(primary_candidate))
        ):
            segment.qwen_asr_text = moss_candidate
            segment.qwen_confidence = qwen_confidence
            accepted += 1
        elif primary_candidate and primary_score >= legacy.QWEN_ASR_ALTERNATE_MIN_SIMILARITY:
            segment.qwen_asr_text = primary_candidate
            segment.qwen_confidence = qwen_confidence
            accepted += 1
        elif moss_supported:
            segment.qwen_asr_text = moss_candidate
            segment.qwen_confidence = qwen_confidence
            accepted += 1
    if projected is not None:
        from collections import Counter
        legacy.record_run_event('qwen_reference_associations',primary_segments=len(segments),
            audio_windows=len(qwen_chunks or []),status_counts=dict(Counter(r['status'] for r in projected.values())),
            text_similarity_is_not_acoustic_confidence=True)
    review_label = "Qwen3-ASR"
    if str(getattr(legacy, "QWEN_ASR_BACKEND", "")) == "api":
        try:
            from twobyteasr.providers.llm_config import (
                asr_api_display,
                qwen_asr_endpoint_from_settings,
            )

            review_label = asr_api_display(
                qwen_asr_endpoint_from_settings(
                    getattr(legacy, "RUNTIME_SETTINGS", {}) or {}
                )
            )
        except Exception:
            review_label = "ASR API"
    print(f"   [完成] {review_label} 复核：{accepted}/{len(segments)} 段获得独立文字证据。")
    return segments


def _alternate_bounds(row):
    """Keep the legacy point-marker span separate from actual ASR evidence."""
    from twobyteasr.recognition.asr import _transcript_interval
    if isinstance(row, dict) and "text" not in row:
        # A bare marker may have no width. This compatibility preview is
        # never accepted as a timed transcript by either ingress below.
        start, end = row.get("start"), row.get("end")
        if (type(start) in (int, float) and type(end) in (int, float)
                and 0 <= end <= start < float("inf")):
            return start, start + .04
    return _transcript_interval(row, "primary reference")


def _partly_timed(row, text, start, end, unusable):
    """The characters of a line whose own provider timed only part of its words, or None."""
    from twobyteasr.recognition.word_ownership import partly_timed_words
    own = () if unusable else (row.get('tokens') or (row.get('provider_source') or {}).get('valid_word_times') or ())
    return partly_timed_words(text, own, start, end) if own else None


def build_alternate_primary_segments(references, timeline_tokens, legacy, backend):
    """Convert any non-MOSS recognizer into the pipeline's primary segment contract."""
    # 三十八轮：API diarization 的 file-local speaker（S00/S01…）经
    # SpeakerIdentityResolver 缝隙透传（未来接 embedding/voice profile 时
    # 在此映射为稳定身份，不动管线契约）。
    from twobyteasr.recognition.speaker_identity import speaker_identity_resolver

    resolver = speaker_identity_resolver()
    segments = []
    # Forced-aligner tokens are this transcript's own words placed in time
    # (aligned per primary row by ``alignment_key``): timing only, never a
    # second opinion on the text, never borrowed by another row.
    from twobyteasr.forced_alignment import segment_alignment_key
    from twobyteasr.timeline.studio_edit_sequence import TemporalIntervalIndex
    from twobyteasr.recognition.independent_review import source_word_text
    from twobyteasr.recognition.word_ownership import (
        ESTIMATED_SOURCES, aligned_tokens, alignment_index, alignment_window)
    from twobyteasr.recognition.time_window_index import TimeWindowIndex
    aligned_by_key = alignment_index(timeline_tokens or ())
    independent = [token for token in (timeline_tokens or ())
                   if not token.get("primary_timing_only") and token.get("timing_basis") != "firered_unverified"
                   and token.get("source") != "qwen-forced-aligner" and not token.get("alignment_key")]
    timeline_index = TimeWindowIndex(independent)
    rows = list(references or [])
    from twobyteasr.recognition.asr import _transcript_interval
    for index, row in enumerate(rows):
        _transcript_interval(row, "primary reference")
        if not isinstance(row.get('text'), str) or not row['text'].strip():
            raise ValueError(f"ASR primary reference[{index}]: invalid or missing text")
    rows.sort(key=lambda row: float(row['start']))
    speakers = TemporalIntervalIndex((round(float(row['start']) * 1000), round(float(row['end']) * 1000),
                                      str(row.get('speaker') or 'S00')) for row in rows)
    for row in rows:
        start, end = _alternate_bounds(row)
        text = row["text"].strip()
        if not legacy.content_only(text):
            continue
        local_speaker = str(row.get("speaker") or "S00")
        speaker = resolver.resolve("", local_speaker)
        row_tokens = list(row.get("tokens") or [])
        streaming=backend in {'vibevoice_1_5b','vibevoice_7b'}
        aligned_own = []
        unassigned = []
        aligned_key = ""
        projected = any(t.get("source") in ESTIMATED_SOURCES for t in row_tokens)
        if aligned_by_key and (not row_tokens or projected) and not streaming:
            aligned_key = segment_alignment_key(local_speaker, row.get("start", 0.0), row.get("end", 0.0))
            aligned_own = aligned_tokens(aligned_by_key, aligned_key, row["text"])
            unassigned = [t for t in aligned_own if t["end"] <= start or t["start"] >= end]
            aligned_own = [t for t in aligned_own if t["end"] > start and t["start"] < end]
            if aligned_own:
                row_tokens = list(aligned_own)
        if row.get('source') == 'qwen_local_language_recovery' and aligned_own:
            # Qwen-ASR windows are input bounds, not measured sentence times.
            # Retain all audio in ASR, then let this transcript's measured word
            # span remove leading/trailing silence before caption grouping.
            start = max(start, min(float(t['start']) for t in aligned_own))
            end = min(end, max(float(t['end']) for t in aligned_own))
        if streaming:
            from twobyteasr.recognition.optional_timing import exact_tokens
            row_tokens=row_tokens or exact_tokens(row,timeline_tokens)
        competing = any(owner != local_speaker for owner in
                        speakers.query(round(start * 1000), round(end * 1000)))
        nearby = list(timeline_index.candidates(start, end))
        if not row_tokens and not streaming and not competing:
            row_tokens = [
                item
                for item in nearby
                if start <= (float(item.get("start", 0.0)) + float(item.get("end", 0.0))) / 2.0 <= end
            ]
        words = []
        partly = None
        for token in row_tokens:
            token_text = legacy.clean_subtitle_text(token.get("text", ""))
            if not legacy.content_only(token_text):
                continue
            token_start = max(start, float(token.get("start", start)))
            token_end = min(end, float(token.get("end", end)))
            if token_end <= token_start:
                if row.get("tokens"):
                    unassigned.append(token)
                continue
            words.append(
                legacy.WordUnit(
                    token_start,
                    token_end,
                    token_text,
                    float(token.get("confidence", 0.78)),
                )
            )
        # True while the characters are only spread over the row bounds (no
        # measured unit placed them); such rows must never count as measured.
        spread = not words and not streaming
        if spread:
            partly = _partly_timed(row, text, start, end,
                                   projected or aligned_own or (row.get("firered_pause") or {}).get("unverified_words"))
            words = ([legacy.WordUnit(*unit, 0.76) for unit in partly] if partly
                     else _distributed_words(text, start, end, 0.76, legacy))
        segments.append(
            legacy.SpeechSegment(
                segment_id=len(segments) + 1,
                start=start,
                end=end,
                text=text,
                confidence=float(row.get("confidence") if row.get("confidence") is not None else (min((w.probability for w in words),default=0.0) if streaming else 0.78)),
                words=words,
                speaker=speaker,
                moss_text="",
                moss_context="",
                primary_source=str(row.get("source") or f"{backend}-primary"),
            )
        )
        segment = segments[-1]
        if row.get('speaker_evidence'):
            segment.caption_arbitration['speaker_evidence']=copy.deepcopy(row['speaker_evidence'])
        if unassigned:
            segment.caption_arbitration["unassigned_word_times"] = copy.deepcopy(unassigned)
        if aligned_own and projected:
            segment.caption_arbitration["prior_display_tokens"] = copy.deepcopy(row["tokens"])
        original_tokens = row.get("tokens") or row_tokens
        if any(t.get('cif_projection') for t in original_tokens):
            # Preserve the decoder slots, including damaged and surplus ones.
            # Positions on a repaired display grid are not measured word times.
            segment.caption_arbitration['paraformer_cif_projection'] = copy.deepcopy(original_tokens)
            segment.caption_arbitration['paraformer_clock_review'] = True
        if row.get("decoder_window"):
            segment.caption_arbitration["decoder_window"] = list(row["decoder_window"])
        if row.get('firered_pause'):
            segment.caption_arbitration['firered_pause'] = copy.deepcopy(row['firered_pause'])
        if row.get('paraformer_pause'):
            evidence = copy.deepcopy(row['paraformer_pause'])
            segment.caption_arbitration['paraformer_pause'] = evidence
            if not evidence['words_usable']:
                segment.caption_arbitration['paraformer_clock_review'] = True
        if streaming:
            segment.caption_arbitration.update(native_model_probability=None,
                confidence_kind='acoustic_alignment_support' if words else 'unknown',
                timing_precision='word-span' if words else 'chunk',
                streaming_chunk_index=row.get('chunk_index'),native_timestamp_source='streaming_chunk_bounds')
            segment.final_timing_owner='FireRed acoustic word alignment' if words else 'VibeVoice chunk bounds (word alignment unavailable)'
            segment.timing_locked=not bool(words)
            if not words:
                legacy.add_review_item(start,'VibeVoice 字级对齐未完成','保留主转写文字、原生身份和块级范围；未知模型概率不作为零概率。',priority=2)
            continue
        if row.get("background_music_evidence"):
            segment.caption_arbitration["background_music_evidence"] = True
        if row.get('recording_edit'):
            segment.caption_arbitration['recording_edit'] = copy.deepcopy(row['recording_edit'])
        if row.get('recovered_speaker'):
            segment.caption_arbitration['recovered_speaker'] = row['recovered_speaker']
        if row.get('provider_source'):
            segment.caption_arbitration['provider_source'] = copy.deepcopy(row['provider_source'])
            available = row['provider_source'].get('confidence_available', True)
            segment.caption_arbitration.update(native_model_probability=segment.confidence if available else None,
                confidence_kind='provider_reported' if available else row['provider_source'].get('confidence_source','not_reported'))
        if aligned_own:
            segment.caption_arbitration["forced_alignment_window"] = alignment_window(aligned_key, aligned_own)
            if row.get('source') == 'qwen_local_language_recovery':
                segment.caption_arbitration.update(native_model_probability=None,confidence_kind='not_reported')
                segment.caption_arbitration['source_window_timing'] = {
                    'window': [float(row['start']),float(row['end'])],
                    'measured': [start,end], 'job':aligned_key}
        # Independent text is evidence, never a replacement word sequence for
        # an unrelated API transcript. Project matching anchors onto this text.
        raw_firered = legacy.clean_subtitle_text(''.join(str(token.get('text','')) for token in nearby))
        candidate, similarity = legacy.best_alternate_window(text, raw_firered)
        coverage = legacy.firered_anchor_coverage(segment, nearby)
        segment.overlapping_speaker_conflict = competing
        observed = legacy.clean_subtitle_text(source_word_text(nearby, start, end, text))
        if observed and not competing:
            segment.firered_text = segment.alternate_text = observed
            segment.alternate_context = raw_firered
        if observed and not competing and candidate and similarity >= .42 and coverage['coverage'] >= .55:
            window = _firered_token_window(nearby, start, end)
            if window:
                segment.firered_start = window['start']
                segment.firered_end = window['end']
                segment.firered_alignment_confidence = min(window['confidence'], coverage['coverage'])
                segment.reference_consensus = similarity
                segment.caption_arbitration = dict(segment.caption_arbitration or {}, timing_evidence=dict(window))
        unverified = bool((row.get("firered_pause") or {}).get("unverified_words")) and not aligned_own
        estimated_axis = any(t.get('source') in ESTIMATED_SOURCES for t in row_tokens)
        primary_words_match = (not spread and not aligned_own and not unverified and not estimated_axis
                               and bool(row.get('tokens'))
                               and legacy.content_only(''.join(word.text for word in segment.words)) == legacy.content_only(text))
        aligner_words_match = (not spread and bool(aligned_own)
                               and legacy.content_only(''.join(word.text for word in segment.words)) == legacy.content_only(text))
        if legacy.content_only(''.join(word.text for word in segment.words)) != legacy.content_only(text):
            partly = _partly_timed(row, text, start, end, projected or unverified or aligned_own)
            confidence = float(row.get('confidence',.76))
            segment.words = ([legacy.WordUnit(*unit, confidence) for unit in partly] if partly
                             else _distributed_words(text, start, end, confidence, legacy))
            spread = True
        # MLX recognition only knows its padded VAD window, not where speech
        # starts and ends: that is not a native sentence time (2026-10-14).
        native_sentence = bool(row.get('timestamp_source')) and row.get('timestamp_source') not in {
            'request_bounds_coarse', 'vad_window'}
        # The provider's own word units, before they are spread per character
        # for display. A multi-character provider word (欢迎, 阿里云, hello) is
        # one measured interval; its inner character times are not measured.
        measured_basis = ('provider_words' if primary_words_match else
                          'aligner_words' if aligner_words_match else '')
        provider_words = [{'text': word.text, 'start_ms': int(round(float(word.start) * 1000)),
                           'end_ms': int(round(float(word.end) * 1000))}
                          for word in segment.words if legacy.content_only(word.text)] if measured_basis else []
        edge_sources = []
        if primary_words_match and (row.get("firered_pause") or {}).get("original_ctc"):
            from twobyteasr.recognition.word_timing_provenance import ACOUSTIC_TIME
            adjusted = {(legacy.clean_subtitle_text(t["text"]), round(t["start"]*1000), round(t["end"]*1000))
                        for t in row_tokens if t.get("end_basis") == ACOUSTIC_TIME}
            for word in provider_words:
                if (word["text"], word["start_ms"], word["end_ms"]) in adjusted:
                    word["end_basis"] = ACOUSTIC_TIME
            # Project rows flatten words to text/start/end. The existing
            # per-edge receipt retains the mixed clock across save and reopen.
            edge_sources = [[None, w.get("end_basis")] for w in provider_words]
        if aligner_words_match:
            from twobyteasr.recognition.word_ownership import alignment_edges
            edge_sources = alignment_edges(provider_words, aligned_own)
        segment.words = legacy.segment_content_timeline(
            segment, nearby if segment.firered_end > segment.firered_start and not (
                primary_words_match or aligner_words_match or native_sentence) else ())
        if primary_words_match:
            segment.final_timing_owner=f'{backend.upper()} word timestamps'
        elif aligner_words_match:
            segment.final_timing_owner='Qwen3-ForcedAligner on primary transcript'
        elif native_sentence:
            segment.final_timing_owner=f'{backend.upper()} native sentence timestamps'
        firered_used = segment.firered_end > segment.firered_start and not native_sentence
        if competing and not measured_basis:
            segment.caption_arbitration['ambiguous_speaker_timing'] = True
        if unverified:
            segment.final_timing_owner = "FireRed window (token timing unverified)"
            segment.caption_arbitration["word_timing"] = {"basis": "unavailable", "source": "firered_legacy"}
        elif estimated_axis:
            segment.final_timing_owner = f'{backend.upper()} sentence bounds (estimated)'
            segment.caption_arbitration = dict(segment.caption_arbitration or {}, word_timing={
                'basis': 'uniform_display_estimate', 'source': 'distributed_timeline',
                'timestamp_source': str(row_tokens[0].get('source') or '')})
        elif not (primary_words_match or aligner_words_match) and (native_sentence or spread) and not firered_used:
            # Only row bounds exist (MOSS Pro cloud segments, sentence-only
            # Flash/Spark/OpenAI-compatible results, MLX VAD windows): the
            # characters are spread evenly for display only. Mark them so the
            # razor and timing repairs never treat them as measured.
            vad_window = row.get('timestamp_source') == 'vad_window'
            if vad_window:
                segment.final_timing_owner = f'{backend.upper()} VAD window bounds (estimated)'
            segment.caption_arbitration = dict(segment.caption_arbitration or {}, word_timing={
                'basis': 'uniform_display_estimate',
                'source': 'partial_provider_words' if partly else 'vad_window_bounds' if vad_window
                else 'api_sentence_bounds' if native_sentence else 'row_bounds',
                'timestamp_source': str(row.get('timestamp_source') or '')})
        elif measured_basis and provider_words:
            # Native single-character units can carry real pauses too. Keep
            # them for grouping, and label subdivisions only where applicable.
            subdivided = any(len(legacy.content_only(word['text'])) > 1 for word in provider_words)
            segment.caption_arbitration = dict(segment.caption_arbitration or {}, word_timing={
                'basis': measured_basis, 'granularity': 'word',
                **({'aligned_edges': edge_sources} if edge_sources else {}),
                **({'display_subdivision': 'even_within_word'} if subdivided else {}),
                'timestamp_source': str(row.get('timestamp_source') or ''),
                'measured_words': provider_words})
    if not segments:
        raise RuntimeError(f"{backend} 主力转写没有生成有效文字。")
    legacy.record_run_event(
        "alternate_primary_asr",
        backend=backend,
        segments=len(segments),
        diarization=False,
    )
    return segments


def alternate_dialogue_coverage_signature(backend, speaker_mode, runtime_context, legacy):
    if backend == "moss" and speaker_mode == "moss":
        return {}
    return {"alternate_coverage_policy": "anonymous-primary-preserving-trustworthy-firered-v1",
            "alternate_coverage_mode": _dialogue_coverage_mode(runtime_context, legacy),
            "alternate_speaker_backend": speaker_mode,
            "alternate_expected_speakers": int(getattr(runtime_context, "expected_speakers", 0) or 0)}


def _note_unchecked_other_speakers(segments, legacy):
    """One review item: other speakers kept by 主播优先 without a second recognizer."""
    speakers = sorted({str(segment.speaker) for segment in segments})
    legacy.add_review_item(
        float(segments[0].start), "其他说话人未核对",
        f"主播优先：本次没有第二套识别（FireRed 未运行）可核对，{len(segments)} 条其他说话人的字幕"
        f"（{'、'.join(speakers)}）已保留、未经核对；若混入背景声或游戏音效，请在工作台删除。",
        str(segments[0].text or ""), priority=2, severity="review")


def apply_alternate_dialogue_coverage(
    segments, references, timeline_tokens, speech_regions, audio_seconds,
    legacy, backend, runtime_context=None,
):
    """Filter existing alternate objects; anonymous candidates are not true identities."""
    mode = _dialogue_coverage_mode(runtime_context, legacy)
    rows = [row for row in sorted(references or [], key=lambda row: float(row["start"]))
            if legacy.content_only(row["text"].strip())]
    if len(rows) != len(segments):
        raise RuntimeError("独立主稿覆盖筛选的原始证据数量不一致；未猜测说话人或复制字幕。")
    from twobyteasr.recognition.word_ownership import aligned_tokens, alignment_index
    aligned_by_key = None
    pairs = []
    for segment, source_row in zip(segments, rows):
        expected_start, expected_end = _alternate_bounds(source_row)
        receipt = (segment.caption_arbitration or {}).get('source_window_timing') or {}
        if source_row.get('source') == 'qwen_local_language_recovery' and receipt:
            if aligned_by_key is None:
                aligned_by_key = alignment_index(timeline_tokens)
            own = aligned_tokens(aligned_by_key, receipt.get('job'), source_row['text'])
            if own and receipt.get('window') == [expected_start,expected_end]:
                measured = [max(expected_start,min(float(t['start']) for t in own)),
                            min(expected_end,max(float(t['end']) for t in own))]
                if receipt.get('measured') == measured:
                    expected_start,expected_end = measured
        if (segment.text != source_row["text"].strip()
                or abs(segment.start - expected_start) > 1e-8
                or abs(segment.end - expected_end) > 1e-8):
            raise RuntimeError("独立主稿覆盖筛选的原始文字或时间证据不一致；未猜测归属。")
        row = dict(source_row, speaker=segment.speaker)
        if backend.startswith("vibevoice_"):
            # Chunk generation has no model probability. Alignment confidence
            # must not be interpreted as native zero-confidence evidence.
            row["confidence"] = None
        pairs.append((segment, row))
    speaker_backend = str(getattr(runtime_context, "speaker_source", "") or
                          ("native" if backend.startswith("vibevoice_") else backend))
    label_source = (
        backend if speaker_backend == "native" else speaker_backend)
    candidates = sorted({str(segment.speaker) for segment in segments})
    selected = select_host_speakers(
        [row for _segment, row in pairs], audio_seconds, legacy,
        runtime_context=runtime_context, label_source=label_source,
    ) if mode != "all_dialogue" else []
    # host_priority keeps another speaker only when a second recognizer heard
    # the same words. Without one (cloud-only, FireRed off; aligner tokens are
    # this transcript's own words) there is nothing to check against, so those
    # lines are kept and listed for review instead of silently dropped: the
    # mode used to become "host only" there (2026-10-15, MOSS Pro).
    independent = any(str(token.get("source") or "") != "qwen-forced-aligner" for token in timeline_tokens or [])
    kept, decisions, unchecked = [], [], []
    dropped, unconfirmed = [], []
    from twobyteasr.recognition.speech_coverage import recovery_speaker
    from twobyteasr.recognition.voice_evidence import KEPT_UNCONFIRMED, judge_line, record_lines
    for segment, row in pairs:
        reason, similarity = "all_dialogue", None
        retain = True
        if mode != "all_dialogue" and not recovery_speaker(segment.speaker):
            overlap = sum(_time_overlap(segment.start, segment.end,
                          float(region["start"]), float(region["end"])) for region in speech_regions)
            context = ""
            if independent:
                nearby = [token for token in timeline_tokens or []
                          if float(token.get("end", 0)) >= segment.start - MOSS_SPEAKER_PAD_SECONDS
                          and float(token.get("start", 0)) <= segment.end + MOSS_SPEAKER_PAD_SECONDS]
                context = legacy.clean_subtitle_text("".join(str(token.get("text", "")) for token in nearby))
                _candidate, similarity = legacy.best_alternate_window(segment.text, context)
            if _speech_label_only(segment.text, legacy):
                retain, reason = False, "not_speech"
            else:
                retain, reason = judge_line(row, voice_seconds=overlap, duration=segment.end - segment.start,
                                            support=similarity or 0.0)
            unvoiced = reason == KEPT_UNCONFIRMED
            if retain and segment.speaker not in selected:
                if mode == "host_only":
                    retain, reason = False, "outside_selected_candidates"
                elif similarity is not None and similarity >= 0.64:
                    reason = "independent_firered_support"
                elif independent and legacy.content_only(context):
                    retain, reason = False, "noncandidate_heard_differently"
                else:
                    reason = "kept_without_second_recognizer"
                    unchecked.append(segment)
            if retain and unvoiced:
                unconfirmed.append(segment)
            if not retain and reason != "outside_selected_candidates":
                dropped.append((segment.start, segment.end, segment.text, reason))
        if retain:
            kept.append(segment)
        decisions.append(dict(segment_id=segment.segment_id, speaker=segment.speaker,
                              start=segment.start, end=segment.end, retained=retain,
                              reason=reason, firered_similarity=similarity))
    summary = dict(dialogue_coverage_mode=mode, backend=backend,
                   primary_backend=backend, speaker_backend=speaker_backend,
                   host_labels=list(selected), candidate_labels=candidates,
                   before_segments=len(segments), after_segments=len(kept),
                   filtered_labels={speaker: dict(segments=sum(not row["retained"] and row["speaker"] == speaker for row in decisions))
                                    for speaker in candidates},
                   executed=True, identity_confirmed=False,
                   selection_source="anonymous_timeline_persistence_and_text_amount",
                   needs_confirmation=mode != "all_dialogue", decisions=decisions,
                   second_recognizer=independent, kept_unchecked=len(unchecked))
    if mode != "all_dialogue":
        for index, segment in enumerate(kept, 1):
            segment.segment_id = index
    # Execute outside the cached conversion so every job records its own policy.
    record_lines(legacy, dropped, unconfirmed, stage="alternate_dialogue_coverage", source=backend)
    legacy.record_run_event("host_filter_summary", **summary)
    if unchecked:
        _note_unchecked_other_speakers(unchecked, legacy)
    if runtime_context is not None:
        recovery = getattr(runtime_context, "speaker_recovery", None)
        if isinstance(recovery, dict):
            recovery["coverage_filter"] = copy.deepcopy(summary)
            if mode != "all_dialogue":
                recovery["needs_confirmation"] = True
    if mode != "all_dialogue":
        legacy.add_review_item(0.0, "主要说话人候选需要确认",
            "已按匿名标签的持续度和发言量执行覆盖筛选；没有声纹或真人身份确认。原始全部候选及筛选区间保存在工程证据中。",
            priority=3)
    if not kept:
        raise RuntimeError("覆盖筛选未保留可靠对白；请使用全部对白并在说话人管理中确认匿名候选。")
    return kept


class _ReviewWindows:
    """TimeWindowIndex with source order and the old zero default for missing endpoints."""

    def __init__(self, rows, *, speech=False):
        self.rows = rows
        bounds = ((row.start, row.end) for row in rows) if speech else (
            (row.get("start", 0.0), row.get("end", 0.0)) for row in rows)
        self.index = TimeWindowIndex([dict(start=a, end=b) for a, b in bounds])

    def between(self, start, end):
        return (self.rows[i] for i in self.index.indices(start, end))


def add_qwen_skeleton_gap_review_items(segments, qwen_chunks, moss_payload, legacy):
    """Flag text supported by Qwen but excluded from the host-only MOSS skeleton."""
    if not legacy.USE_QWEN_ASR_REFERENCE:
        return 0
    host_speakers = set(moss_payload.get("host_speakers") or [])
    if not host_speakers or not qwen_chunks:
        return 0
    candidates = []
    host_times = _ReviewWindows(segments, speech=True)
    qwen_times = _ReviewWindows(qwen_chunks)
    for item in moss_payload.get("segments") or []:
        speaker = str(item.get("speaker") or "S00")
        if speaker in host_speakers:
            continue
        start = max(0.0, float(item.get("start", 0.0)))
        end = max(start, float(item.get("end", start)))
        duration = end - start
        text = legacy.clean_subtitle_text(item.get("text", ""))
        if duration < 0.45 or len(legacy.content_only(text)) < 3:
            continue
        host_overlap = sum(
            _time_overlap(start, end, segment.start, segment.end)
            for segment in host_times.between(start, end)
        )
        if host_overlap / max(0.01, duration) >= 0.20:
            continue
        qwen_context = legacy.clean_subtitle_text(
            " ".join(
                legacy.clean_subtitle_text(chunk.get("text", ""))
                for chunk in qwen_times.between(start - .30, end + .30)
                if float(chunk.get("end", 0.0)) >= start - 0.30
                and float(chunk.get("start", 0.0)) <= end + 0.30
            )
        )
        if not legacy.content_only(qwen_context):
            continue
        qwen_candidate, similarity = legacy.best_alternate_window(text, qwen_context)
        if not qwen_candidate or similarity < 0.64:
            continue
        candidates.append((similarity, start, end, speaker, text))

    # Keep the review track useful on noisy program audio: retain at most the
    # strongest twelve gaps, then restore timeline order for editors.
    candidates.sort(key=lambda row: (-row[0], row[1]))
    selected = sorted(candidates[:12], key=lambda row: row[1])
    for similarity, start, _end, speaker, text in selected:
        legacy.add_review_item(
            start,
            "Qwen骨架缺口",
            f"MOSS 将该段归为节目/角色声 {speaker}，Qwen 文字支持 {similarity:.0%}；不自动写入主播轨",
            text,
            priority=2,
            severity="info",
        )
    legacy.record_run_event(
        "qwen_skeleton_gap_review",
        candidate_count=len(candidates),
        emitted_count=len(selected),
    )
    if selected:
        print(f"   [Qwen骨架缺口] {len(selected)} 段写入独立复核轨，不混入主播字幕。")
    return len(selected)


def restore_qwen_supported_dialogue_segments(
    segments,
    qwen_chunks,
    moss_payload,
    firered_tokens,
    speech_regions,
    legacy,
    runtime_context=None,
):
    """Restore non-host MOSS speech when Qwen independently supports its text."""
    if _dialogue_coverage_mode(runtime_context, legacy) != "host_priority":
        return segments, 0
    host_speakers = set(moss_payload.get("host_speakers") or [])
    if not host_speakers or not qwen_chunks:
        return segments, 0
    restored = []
    others = moss_payload.get("segments") or []
    host_times = _ReviewWindows(segments, speech=True)
    qwen_times = _ReviewWindows(qwen_chunks)
    moss_times = _ReviewWindows(others)
    token_times = _ReviewWindows(firered_tokens or ())
    for index, item in enumerate(others):
        speaker = str(item.get("speaker") or "S00")
        if speaker in host_speakers:
            continue
        start = max(0.0, float(item.get("start", 0.0)))
        end = max(start + 0.01, float(item.get("end", start)))
        duration = end - start
        raw_text = str(item.get("text", "") or "")
        if getattr(runtime_context, "task_language", "") == "ja":
            from twobyteasr.subtitle_rules.language_rules import japanese_display_source
            raw_text = japanese_display_source(raw_text)
        text = legacy.clean_subtitle_text(raw_text)
        # The review recogniser has to have heard these words (below), so the
        # voice detector's opinion adds nothing here.
        if _speech_label_only(text, legacy):
            continue
        if any(
            segment.speaker == speaker
            and _time_overlap(start, end, segment.start, segment.end) / max(0.01, duration) >= 0.5
            for segment in host_times.between(start, end)
        ):
            continue
        matched_qwen_chunks = [
            chunk for chunk in qwen_times.between(start - .30, end + .30)
            if float(chunk.get("end", 0.0)) >= start - 0.30
            and float(chunk.get("start", 0.0)) <= end + 0.30
        ]
        qwen_context = legacy.clean_subtitle_text(" ".join(
            legacy.clean_subtitle_text(chunk.get("text", ""))
            for chunk in matched_qwen_chunks
        ))
        qwen_candidate, qwen_similarity = legacy.best_alternate_window(
            text, qwen_context
        )
        if not qwen_candidate or qwen_similarity < 0.64:
            continue
        nearby_tokens = [
            token for token in token_times.between(start - MOSS_SPEAKER_PAD_SECONDS, end + MOSS_SPEAKER_PAD_SECONDS)
            if float(token.get("end", 0.0)) >= start - MOSS_SPEAKER_PAD_SECONDS
            and float(token.get("start", 0.0)) <= end + MOSS_SPEAKER_PAD_SECONDS
        ]
        aligned_window = None
        if nearby_tokens and all(token.get("source") == "qwen-forced-aligner" for token in nearby_tokens):
            # Aligner tokens repeat this transcript: timing of this speaker's
            # own segment only, never a second text source.
            from twobyteasr.forced_alignment import segment_alignment_key
            key = segment_alignment_key(item.get("speaker"), item.get("start", 0.0), item.get("end", 0.0))
            from twobyteasr.recognition.word_ownership import aligned_tokens, alignment_index, alignment_window
            own = aligned_tokens(alignment_index(nearby_tokens), key, str(item.get("text") or ""))
            firered_context, firered_candidate, firered_similarity, firered_window = "", "", 0.0, None
            if own:
                aligned_window = alignment_window(key, own)
        else:
            firered_context = legacy.clean_subtitle_text(
                "".join(token.get("text", "") for token in nearby_tokens)
            )
            firered_candidate, firered_similarity = legacy.best_alternate_window(
                text, firered_context
            )
            firered_window = (
                _firered_token_window(nearby_tokens, start, end)
                if firered_candidate and firered_similarity >= 0.42
                else None
            )
        qwen_confidences = []
        for chunk in matched_qwen_chunks:
            try:
                confidence = float(chunk.get("confidence"))
            except (TypeError, ValueError):
                continue
            if 0.0 <= confidence <= 1.0:
                qwen_confidences.append(confidence)
        qwen_confidence = (
            sum(qwen_confidences) / len(qwen_confidences)
            if qwen_confidences
            else 0.0
        )
        overlap_conflict = any(
            other_index != index
            and str(other.get("speaker") or "S00") != speaker
            and _time_overlap(start, end, float(other["start"]), float(other["end"]))
            >= MOSS_OVERLAP_CONFLICT_SECONDS
            for other_index in moss_times.index.indices(start, end)
            for other in (others[other_index],)
        )
        restored.append(legacy.SpeechSegment(
            segment_id=0,
            start=start,
            end=max(end, start + legacy.MIN_SUBTITLE_SECONDS),
            text=text,
            confidence=0.70,
            words=_distributed_words(text, start, end, 0.70, legacy),
            speaker=speaker,
            moss_text=text,
            moss_context=text,
            alternate_text=firered_candidate if firered_similarity >= 0.42 else "",
            alternate_context=firered_context,
            qwen_asr_text=qwen_candidate,
            qwen_asr_context=qwen_context,
            firered_start=(firered_window["start"] if firered_window else 0.0),
            firered_end=(firered_window["end"] if firered_window else 0.0),
            firered_alignment_confidence=(
                firered_window["confidence"] if firered_window else 0.0
            ),
            qwen_confidence=qwen_confidence,
            overlapping_speaker_conflict=overlap_conflict,
            timing_locked=overlap_conflict,
            firered_text=firered_candidate if firered_similarity >= 0.42 else "",
            primary_source="moss-dialogue-qwen-restored",
            reference_consensus=max(qwen_similarity, firered_similarity),
            caption_arbitration=({"timing_evidence": dict(firered_window)} if firered_window
                                 else {"forced_alignment_window": aligned_window} if aligned_window else {}),
        ))
    if not restored:
        return segments, 0
    combined = list(segments) + restored
    combined.sort(key=lambda segment: (segment.start, segment.end, segment.speaker))
    for segment_id, segment in enumerate(combined, 1):
        segment.segment_id = segment_id
    legacy.record_run_event(
        "dialogue_segments_restored",
        dialogue_coverage_mode="host_priority",
        restored_count=len(restored),
        restored_by_speaker={
            speaker: sum(item.speaker == speaker for item in restored)
            for speaker in sorted({item.speaker for item in restored})
        },
        evidence="moss+qwen",
    )
    return combined, len(restored)


def _review_witnesses(segments, legacy, timeline_tokens=None):
    """{line id: [texts of the other models that count for it]} (recognition/review_decision.py)."""
    from twobyteasr.recognition.review_decision import ReviewGate
    gate = ReviewGate(segments, timeline_tokens=timeline_tokens, terms=())
    result = {}
    for segment in segments:
        # FireRed wrote these rows, so its own words cannot confirm them.
        own = str(segment.primary_source or "").startswith("firered")
        texts, _silent = gate.witnesses(segment, {
            "firered": "" if own else segment.firered_text or segment.alternate_text,
            "qwen": segment.qwen_asr_text,
        })
        result[id(segment)] = [text for text in (texts["firered"], texts["qwen"]) if text]
    return result


def _fusion_sources(segments, originals, *, primary_model, axis_model, review_model):
    # Dialogue restoration renumbers the original objects. Snapshot those same
    # rows only after assigning the final IDs and the real model identities.
    for segment in segments:
        segment.caption_arbitration = dict(segment.caption_arbitration or {})
        # Field names (firered_text / qwen_asr_text) are historical slots, not model IDs.
        segment.caption_arbitration['source_models'] = dict(
            primary='firered' if segment.primary_source == 'firered-gap-fill' else primary_model,
            timeline=axis_model,
            review=review_model)
    return [copy.copy(row) for row in originals] if originals is not None else segments


def reconcile_firered_moss_qwen(segments, legacy, *, timeline_tokens=None):
    """Let two independent recognisers correct a line, a few characters at a time.

    2026-12-26: nothing here replaces a whole line any more. The line's own text
    used to stand in as the second witness, so one reviewing model could rewrite
    it. Lines on which the others clearly disagree are listed for the user.
    """
    from twobyteasr.recognition.review_decision import heard_note, pending_items
    from twobyteasr.recognition.voice_evidence import KEPT_UNCONFIRMED
    segments = legacy.apply_reference_consensus_corrections(segments, timeline_tokens=timeline_tokens)
    from twobyteasr.subtitle_rules.language_rules import is_japanese
    # Japanese kanji are not traditional Chinese: compare as written.
    simplify = (lambda text: text) if is_japanese() else legacy.simplify_chinese
    witnesses = _review_witnesses(segments, legacy, timeline_tokens)
    listed = set()
    for segment, detail in pending_items(segments):
        listed.add(segment.segment_id)
        legacy.add_review_item(segment.start, "多模型争议", detail, segment.text,
                               priority=2, segment_id=segment.segment_id)
    disagreeing = 0
    for segment in segments:
        primary = legacy.clean_subtitle_text(simplify(segment.text))
        if not primary:
            continue
        supports = [legacy.clean_subtitle_text(simplify(text)) for text in witnesses[id(segment)]]
        supports = [text for text in supports if text]
        if not supports:
            continue
        scores = [legacy.asr_consensus_similarity(primary, text) for text in supports]
        best_support = max(scores)
        note = heard_note(dict(zip(("firered", "qwen"), supports)))
        if len(supports) == 2:
            consensus = legacy.asr_consensus_similarity(*supports)
            segment.reference_consensus = consensus
            if len(legacy.content_only(primary)) >= 4 and consensus >= 0.76 and best_support < 0.62:
                disagreeing += 1
                listed.add(segment.segment_id)
                legacy.add_review_item(
                    segment.start,
                    "多模型文本冲突",
                    f"另外两个模型彼此一致，但和字幕这一行明显不同；字幕保持原样。{note}",
                    segment.text,
                    priority=3,
                    segment_id=segment.segment_id,
                )
        # Already listed when the line was built: nobody but its writer heard it.
        unheard = (segment.caption_arbitration or {}).get("voice_evidence") == KEPT_UNCONFIRMED
        # The score alone says little (2026-12-26, human transcripts): nine in ten of
        # the lines it listed were fully confirmed by the reviewing model and held no
        # more errors than the others. Below .80 support seven in ten had one.
        doubtful = best_support < 0.58 or (segment.confidence < 0.62 and best_support < 0.80)
        if segment.segment_id not in listed and not unheard and doubtful:
            legacy.add_review_item(
                segment.start,
                "多模型争议",
                f"主稿证据分 {segment.confidence:.2f}，最佳外部支持 {best_support:.0%}。{note}",
                segment.text,
                priority=2,
                segment_id=segment.segment_id,
            )
    from twobyteasr.glossary.adaptive_delivery import fusion
    fusion(segments)
    print(f"   [完成] 本地仲裁：{len(listed)}/{len(segments)} 段保留主稿并列入待核对"
          + (f"，其中 {disagreeing} 段另外两个模型都不同意。" if disagreeing else "。"))
    return segments


def _disputed_segments(segments, legacy):
    disputed = []
    witnesses = _review_witnesses(segments, legacy)
    for segment in segments:
        primary = segment.text
        supports = witnesses[id(segment)]
        external_consensus = legacy.asr_consensus_similarity(*supports) if len(supports) == 2 else 0.0
        primary_support = max(
            [legacy.asr_consensus_similarity(primary, value) for value in supports] or [0.0]
        )
        if (
            not segment.overlapping_speaker_conflict
            and (
                segment.confidence < 0.55
                or (external_consensus >= 0.80 and primary_support < 0.68)
            )
        ):
            severity = (
                max(0.0, 0.62 - float(segment.confidence)) * 2.0
                + max(0.0, external_consensus - primary_support)
            )
            disputed.append((severity, segment))
    if len(disputed) <= 24:
        return [segment for _, segment in sorted(disputed, reverse=True, key=lambda item: item[0])]

    # 不再只复核视频开头的前24条：按全片六个时间窗抽高风险项，再用全局高风险补齐。
    end_time = max(segment.end for _, segment in disputed)
    selected = []
    selected_ids = set()
    for bucket in range(6):
        left = end_time * bucket / 6.0
        right = end_time * (bucket + 1) / 6.0
        rows = sorted(
            (item for item in disputed if left <= item[1].start < right),
            reverse=True,
            key=lambda item: item[0],
        )[:4]
        for _, segment in rows:
            selected.append(segment)
            selected_ids.add(segment.segment_id)
    for _, segment in sorted(disputed, reverse=True, key=lambda item: item[0]):
        if len(selected) >= 24:
            break
        if segment.segment_id not in selected_ids:
            selected.append(segment)
            selected_ids.add(segment.segment_id)
    return selected[:24]


def safe_review_disputes_with_firered_llm(segments, shared_audio, legacy):
    """FireRed-LLM 是争议复核增强；失败不应让整批主识别报废。"""
    try:
        return review_disputes_with_firered_llm(segments, shared_audio, legacy)
    except CancelledError:
        raise
    except Exception as exc:
        legacy.add_review_item(
            0.0,
            "FireRed-LLM跳过",
            f"可选复核失败，已保留 MOSS/FireRed/Qwen 主链结果：{exc}",
            priority=2,
        )
        print(f"   [警告] FireRedASR2-LLM 可选复核失败，继续主流程：{exc}")
        return segments


def review_disputes_with_firered_llm(segments, shared_audio, legacy):
    disputes = _disputed_segments(segments, legacy)
    if not disputes:
        print("   FireRedASR2-LLM：没有满足门槛的争议片段，跳过。")
        return segments
    endpoint = os.environ.get("FIRERED_LLM_ENDPOINT", "").strip().rstrip("/")
    if not endpoint:
        # Local FireRed LLM is now a first-class Primary/Review backend. Running
        # this legacy optional pass as well would load the 8B model twice.
        return segments
    if endpoint:
        from twobyteasr.providers.llm_config import validate_transport_url

        validate_transport_url(endpoint, "FireRed-LLM 服务")
    paths = _script_paths(legacy)
    local_ready = all(
        os.path.exists(path)
        for path in (
            os.path.join(paths["firered_llm"], "model.pth.tar"),
            os.path.join(paths["firered_llm"], "asr_encoder.pth.tar"),
            os.path.join(paths["firered_llm"], "Qwen2-7B-Instruct", "config.json"),
            paths["firered_llm_worker"],
        )
    )
    if local_ready:
        try:
            import torch

            local_ready = torch.cuda.is_available() and torch.cuda.get_device_properties(0).total_memory / (1024 ** 3) >= FIRERED_LLM_MIN_GPU_GB
        except Exception:
            local_ready = False
    if not endpoint and not local_ready:
        print(
            f"   FireRedASR2-LLM：发现 {len(disputes)} 个争议片段，但本机显存/模型条件不足，"
            "保留给云端模型受限校对并列入复核清单。"
        )
        return segments

    with tempfile.TemporaryDirectory(prefix="firered_llm_") as temp_dir:
        jobs = []
        for index, segment in enumerate(disputes, 1):
            start = max(0.0, segment.start - 0.40)
            end = min(len(shared_audio) / legacy.AUDIO_SAMPLE_RATE, segment.end + 0.40)
            left = int(round(start * legacy.AUDIO_SAMPLE_RATE))
            right = int(round(end * legacy.AUDIO_SAMPLE_RATE))
            wav_path = os.path.join(temp_dir, f"dispute_{index:03d}.wav")
            legacy.write_pcm16_wav(wav_path, shared_audio[left:right])
            jobs.append({"segment_id": segment.segment_id, "path": wav_path, "start": start, "end": end})

        results = {}
        if endpoint:
            import requests

            for job in jobs:
                _parallel_cancel_poll()
                with open(job["path"], "rb") as audio_file:
                    response = requests.post(
                        endpoint,
                        data={"model": os.environ.get("FIRERED_LLM_MODEL", "FireRedASR2-LLM"), "response_format": "json"},
                        files={"file": (os.path.basename(job["path"]), audio_file, "audio/wav")},
                        timeout=600,
                    )
                response.raise_for_status()
                payload = response.json()
                results[job["segment_id"]] = payload.get("text", "")
        else:
            manifest_path = os.path.join(temp_dir, "manifest.json")
            output_path = os.path.join(temp_dir, "results.json")
            Path(manifest_path).write_text(
                json.dumps({"jobs": jobs}, ensure_ascii=False), encoding="utf-8"
            )
            process = subprocess.Popen(
                python_utf8_command([paths["firered_llm_python"], "-I", paths["firered_llm_worker"], "--manifest", manifest_path, "--output", output_path, "--model-dir", paths["firered_llm"]]),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=utf8_worker_environment(),
                cwd=os.path.dirname(paths["firered_llm_python"]) or None,
                **hidden_subprocess_kwargs(),
            )
            output_queue = queue.Queue()

            def read_llm_output():
                try:
                    output_queue.put(process.communicate())
                except Exception as exc:
                    output_queue.put(exc)

            reader = threading.Thread(target=read_llm_output, daemon=True)
            reader.start()
            try:
                deadline = time.monotonic() + 3600
                while process.poll() is None:
                    if time.monotonic() > deadline:
                        raise TimeoutError("FireRedASR2-LLM 子进程超过 60 分钟未完成。")
                    if _cancel_requested():
                        raise KeyboardInterrupt("用户取消 FireRedASR2-LLM 复核。")
                    time.sleep(0.5)
                received = output_queue.get(timeout=5)
                if isinstance(received, Exception):
                    raise received
                stdout_data, stderr_data = received
            except BaseException:
                stop_process_tree(process)
                raise
            if process.returncode != 0:
                raise RuntimeError("FireRedASR2-LLM 子进程失败：" + (stderr_data or "")[-1600:])
            with open(output_path, "r", encoding="utf-8") as file:
                for item in json.load(file).get("results", []):
                    # 坏条目逐项跳过：单个非法 id 不应让整个争议复核阶段作废。
                    try:
                        segment_id = int(item["segment_id"])
                    except (KeyError, TypeError, ValueError):
                        print(
                            "      [警告] FireRed-LLM 结果含非法 segment_id，"
                            f"已跳过该条：{item.get('segment_id')!r}"
                        )
                        continue
                    results[segment_id] = item.get("text", "")

    attached = 0
    by_id = {segment.segment_id: segment for segment in segments}
    for segment_id, text in results.items():
        segment = by_id.get(int(segment_id))
        if segment is None:
            continue
        cleaned = legacy.clean_subtitle_text(text)
        if not legacy.content_only(cleaned):
            continue
        segment.firered_llm_text = cleaned
        segment.firered_llm_context = cleaned
        attached += 1
    print(f"   [完成] FireRedASR2-LLM：{attached}/{len(disputes)} 个争议片段获得额外证据。")
    return segments


def _cuda_total_memory_gb():
    try:
        from twobyteasr.system.hardware import collect_gpu_telemetry
        value = collect_gpu_telemetry().get("total_vram_gb")
        return float(value) if value is not None else 0.0
    except Exception:
        return 0.0


def _cuda_free_memory_gb():
    """返回 device 0 当前空闲显存（GB）；多卡时取所有设备的最小空闲值。"""
    try:
        from twobyteasr.system.hardware import collect_gpu_telemetry
        value = collect_gpu_telemetry().get("free_vram_gb")
        return float(value) if value is not None else 0.0
    except Exception:
        return 0.0


def _gpu_runtime_snapshot():
    try:
        from twobyteasr.system.hardware import collect_gpu_telemetry
        return dict(collect_gpu_telemetry())
    except Exception as exc:
        return {"status": "UNKNOWN", "probe_error": f"{type(exc).__name__}: {exc}", "total_vram_gb": None, "free_vram_gb": None}


def process_media(media_path, file_index, file_total, legacy, runtime_context=None):
    from contextlib import ExitStack

    with ExitStack() as background:
        return _process_media(media_path, file_index, file_total, legacy, runtime_context, background)


def _process_media(media_path, file_index, file_total, legacy, runtime_context, background):
    runtime_context = runtime_context or get_runtime_context()
    from twobyteasr.recognition.text_ai_plan import text_ai_plan
    task_settings = runtime_context.asr_settings_snapshot or legacy.RUNTIME_SETTINGS
    text_plan = text_ai_plan(task_settings, purpose=runtime_context.recognition_purpose)
    runtime_context.reset_for_media()
    runtime_context.media_path = str(media_path)
    runtime_context.media_index = file_index
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    runtime_context.media_identity = media_identity_for_task(media_path, runtime_context)
    if runtime_context.recognition_snapshot:
        runtime_context.media_identity["fingerprint"] = runtime_context.recognition_snapshot["fingerprint"]
    legacy.reset_review_items()
    started = time.perf_counter()
    base_name = os.path.splitext(os.path.basename(media_path))[0]
    txt_path, srt_path = legacy.output_paths_for_media(media_path)
    # 2026-10-24: one picked track of a multi-track file (home page) is heard
    # on its own (audio_stream_choice); {} for a whole file, as before.
    from twobyteasr.recognition.audio_stream_choice import active_choice, choice_label
    audio_stream = active_choice(media_path, runtime_context)
    timeline_fps = legacy.detect_timeline_fps(media_path)
    if getattr(runtime_context, "recognition_snapshot", None):
        media_assets = runtime_context.recognition_snapshot["project"].get("media_pool", [])
        timeline_fps = next((float(a.get("video_metadata", {}).get("fps") or 0)
                             for a in media_assets if a.get("video_metadata", {}).get("fps")), timeline_fps)
    cache_context = legacy.media_cache_context(media_path)
    legacy.begin_media_report(media_path, cache_context)
    vocal_pcm, cache_context = prepare_pre_asr_audio(
        media_path, cache_context, runtime_context, legacy, task_settings, audio_stream)
    runtime_context.alignment_checkpoint_dir = os.path.join(cache_context['cache_dir'], 'alignment-checkpoints')
    from twobyteasr.recognition import grouping_checkpoint
    grouping_draft = grouping_checkpoint.load(runtime_context, cache_context=cache_context)
    if grouping_draft is not None:
        return grouping_checkpoint.resume(grouping_draft, context=runtime_context, legacy=legacy,
            cache_context=cache_context, file_index=file_index, file_total=file_total, started=started)
    paths = _script_paths(legacy)
    primary_backend = str(getattr(legacy, "PRIMARY_ASR_BACKEND", "moss"))
    from twobyteasr.recognition.speech_recovery_project import validate_range_backend
    validate_range_backend(runtime_context.recognition_snapshot, primary_backend)
    analysis_transcript = str(
        getattr(runtime_context, "recognition_purpose", "final") or "final"
    ) == "analysis"
    stage_total = 8 if analysis_transcript else 11 - int(not text_plan.polish)
    stage_index = 0
    incremental_primary_rows = []

    print("\n" + "=" * 72)
    print(f"[文件 {file_index}/{file_total}] {os.path.basename(media_path)}")
    if audio_stream:
        print(f"   识别音轨：{choice_label(audio_stream)}（0:a:{audio_stream['ordinal']}，"
              f"串流 {audio_stream['stream_index']}，起点 {audio_stream['offset_ms']:.0f} ms）")
        legacy.record_run_event("audio_stream_selected", media_path=media_path, label=choice_label(audio_stream),
                                audio_stream_ordinal=audio_stream["ordinal"],
                                audio_stream_index=audio_stream["stream_index"],
                                offset_ms=audio_stream["offset_ms"], lead_ms=audio_stream["lead_ms"],
                                cache_dir=cache_context["cache_dir"])
    print(f"   缓存目录：{cache_context['cache_dir']}")
    if analysis_transcript:
        print("   [分析稿] 仅运行主力 ASR、必要时间轴与本地断句；跳过复核和云端校对。")
        legacy.record_run_event(
            "analysis_transcript_pipeline",
            primary_backend=primary_backend,
            skips=["review_asr", "firered_llm", "cloud_polish", "ai_grouping"],
        )

    # 三十六轮：API 主力不再走增量——增量把整块 45s 当"语音区间"传下去，
    # 25s 硬切块边界落在连续语流中间，多句共享一个时间戳（异环自行车
    # 实录：0→25.2 一整行 21 句话）。全量路径先跑 FireRedVAD/轻量 VAD，
    # 按真实人声区间 + 10s 上限切块。代价：API 主力失去流式 provisional。
    if vocal_pcm is None and primary_backend in INCREMENTAL_PRIMARY_BACKENDS:
        try:
            from twobyteasr.recognition.asr import NoRecognizedTextError
            from twobyteasr.recognition.incremental_asr import IncrementalASRPipeline
            from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE

            metadata = GLOBAL_MEDIA_SERVICE.metadata(media_path)
            token = getattr(runtime_context, "cancellation_token", None)
            cancelled = lambda: bool(token is not None and token.is_cancelled)
            model_settings = dict(getattr(legacy, "RUNTIME_SETTINGS", {}).get("models", {}) or {})
            model_revision = str(model_settings.get(primary_backend) or "configured")
            from twobyteasr.system.platform_media import executable_name
            ffmpeg_path = Path(__file__).resolve().parent / "tools" / "ffmpeg" / "bin" / executable_name("ffmpeg")

            def recognize_incremental(chunk_path, spec):
                duration = max(0.02, (spec.end_ms - spec.start_ms) / 1000.0)
                try:
                    return legacy.transcribe_primary_reference(
                        primary_backend,
                        str(chunk_path),
                        [{"start": 0.0, "end": duration}],
                        None,
                        duration,
                    )
                except NoRecognizedTextError:
                    # A silent chunk (in-process or the packaged app's worker).
                    if primary_backend in INCREMENTAL_PRIMARY_BACKENDS:
                        return []
                    raise

            incremental_started = time.perf_counter()
            from twobyteasr.glossary.adaptive_delivery import input_signature
            adaptive_input = input_signature("primary_"+primary_backend,runtime_context)
            incremental_pipeline = IncrementalASRPipeline(
                media_path,
                duration_ms=metadata.duration_ms,
                backend=primary_backend,
                model_revision=model_revision,
                settings={"sample_rate": legacy.AUDIO_SAMPLE_RATE,
                          "requested_locale": runtime_context.requested_language,
                          "speaker_source": runtime_context.speaker_source,
                          **({"adaptive_input": adaptive_input} if adaptive_input else {})},
                ffmpeg_path=ffmpeg_path,
                cache_root=Path(cache_context["cache_dir"]) / "incremental-asr",
                recognize_chunk=recognize_incremental,
                event_sink=lambda delta: legacy.record_run_event("cue_delta", **delta.to_payload()),
                cancelled=cancelled,
                audio_stream=audio_stream or None,
            )
            incremental_primary_rows = list(incremental_pipeline.run())
            runtime_context.asr_provisional_cues = [dict(item) for item in incremental_primary_rows]
            runtime_context.asr_manifest_key = incremental_pipeline.identity.key
            legacy.record_run_event(
                "incremental_asr_completed",
                backend=primary_backend,
                cue_count=len(incremental_primary_rows),
                manifest_key=incremental_pipeline.identity.key,
                elapsed_seconds=round(time.perf_counter() - incremental_started, 3),
            )
        except InterruptedError:
            if getattr(getattr(runtime_context, "cancellation_token", None), "is_cancelled", False):
                raise CancelledError("增量识别已取消。")
            raise
        except Exception as exc:
            incremental_primary_rows = []
            legacy.record_run_event(
                "incremental_asr_fallback",
                backend=primary_backend,
                error=str(exc),
            )
            print(f"   [提示] 增量识别准备失败，回退现有完整流程：{exc}")

    from twobyteasr.recognition.streaming_input import create_live_input
    live_input=None if vocal_pcm is not None else create_live_input(runtime_context,legacy,sys.modules[__name__],media_path,
        cache_context,timeline_fps,paths,text_plan)
    runtime_context.input_session=live_input
    stage_index += 1
    shared_audio = legacy.run_timed_stage(
        stage_index, stage_total, "统一 16k 音频采样时钟", "CPU+磁盘缓存",
        lambda: vocal_pcm if vocal_pcm is not None else
        live_input.complete_audio() if live_input is not None else legacy.load_shared_audio(media_path, cache_context)
    )
    audio_seconds = len(shared_audio) / legacy.AUDIO_SAMPLE_RATE
    from twobyteasr.recognition.streaming_recognition import eligible, LongMediaPipeline
    from twobyteasr.system.task_resources import task_budget
    runtime_context.execution_budget = task_budget()
    stream_ok, stream_reason = eligible(runtime_context, legacy, audio_seconds)
    from twobyteasr.recognition import local_live
    local_stream = local_live.admitted(runtime_context, legacy, audio_seconds)
    if local_stream:
        stream_ok, stream_reason = True, 'local_paraformer_windows'
    long_pipeline = live_input.graph if live_input is not None else None
    if stream_ok and long_pipeline is None:
        long_pipeline = LongMediaPipeline(context=runtime_context, legacy=legacy, pipeline=sys.modules[__name__],
            media_path=media_path, cache_context=cache_context, audio=shared_audio,
            seconds=audio_seconds, fps=timeline_fps, paths=paths, text_plan=text_plan)
        runtime_context.long_pipeline = long_pipeline
        runtime_context.primary_ready_callback = long_pipeline.accept
    # MAI request labels are scoped to uploads, not to text processing
    # shards. Partition the actual primary draft once without changing labels.
    from twobyteasr.providers.mai_transcribe import is_mai_endpoint
    mai_stream = (long_pipeline is None and is_mai_endpoint(runtime_context.asr_endpoint_snapshot or {})
        and audio_seconds > 25*60 and primary_backend=='api' and runtime_context.recognition_purpose=='final'
        and runtime_context.requested_language in ('zh','zh-CN','zh-Hans','auto') and not runtime_context.enable_term_search
        and legacy.FIRERED_ASR_BACKEND=='local' and legacy.USE_FIRERED_BOUNDARY_REFINEMENT
        and runtime_context.speaker_source in ('native','single')
        and not (legacy.USE_QWEN_ASR_REFERENCE and legacy.QWEN_ASR_BACKEND!='off')
        and not (runtime_context.recognition_snapshot or {}).get('language_recovery_policy'))
    def make_mai_graph():
        graph = LongMediaPipeline(context=runtime_context,legacy=legacy,pipeline=sys.modules[__name__],
            media_path=media_path,cache_context=cache_context,audio=shared_audio,
            seconds=audio_seconds,fps=timeline_fps,paths=paths,text_plan=text_plan,
            recording_mode=True)
        background.callback(graph.close)
        runtime_context.long_pipeline = graph
        return graph
    if mai_stream:
        long_pipeline = make_mai_graph()
        runtime_context.primary_ready_callback = long_pipeline.native_recording_ready
        stream_ok,stream_reason = True,'mai_time_slices'
    legacy.record_run_event('long_pipeline_admission', admitted=stream_ok, reason=stream_reason,
        budget=vars(runtime_context.execution_budget))
    legacy.record_run_event("task_audio_ready", seconds=round(audio_seconds, 3))
    from twobyteasr.recognition.speaker_evidence import save_speaker_evidence, fuse_moss_speakers
    speaker_audit_root = Path(cache_context["cache_dir"]) / "speaker-evidence"
    # 2026-10-22: every forced-alignment receipt (MFA raw tiers, Qwen3 raw slots) is kept whole here.
    from twobyteasr.recognition.timing_evidence import FOLDER as _TIMING_EVIDENCE
    timing_evidence_root = Path(cache_context["cache_dir"]) / _TIMING_EVIDENCE
    save_speaker_evidence(speaker_audit_root, "task-input", {
        "path": media_path, "seconds": audio_seconds, "samples": len(shared_audio),
        "sample_rate": legacy.AUDIO_SAMPLE_RATE, "time_domain": "timeline" if runtime_context.recognition_snapshot else "source",
        "snapshot": runtime_context.recognition_snapshot.get("fingerprint", ""),
        "audio_sha256": __import__('twobyteasr.recognition.alignment_audio',fromlist=['cached_pcm_digest']).cached_pcm_digest(shared_audio),
        "job_id": runtime_context.job_id,
        "project_id": runtime_context.recognition_snapshot.get("project_id", ""),
        "shared_by": ["primary", "vad", "firered", "alignment", "voiceprint", "review"],
    })

    from moss_worker import audio_fingerprint
    moss_signature = {**_moss_stage_signature(paths),
                      "task_audio_fingerprint": audio_fingerprint(shared_audio, legacy.AUDIO_SAMPLE_RATE)}

    def audit_branch(name):
        legacy.record_run_event("recognition_branch_input", branch=name, input_path=media_path,
            sample_rate=legacy.AUDIO_SAMPLE_RATE, samples=len(shared_audio), start_seconds=0,
            end_seconds=audio_seconds, fingerprint=runtime_context.media_identity.get("fingerprint", ""),
            job_id=runtime_context.job_id, media_sha256=runtime_context.media_identity.get("sha256", ""))

    def primary_signature(regions):
        fast_mai = mai_independent_cache
        from twobyteasr.recognition.word_ownership import local_clock_signature
        signature = {
            "backend": primary_backend,
            "vad": None if fast_mai else regions,
            **local_clock_signature(primary_backend),
            **(
                # 三十六轮 bump v2：VAD 区间 + 10s 短块 + 切分缝
                # 不互 pad（v1=verbose_json 25s 块），旧缓存不复活。
                # 四十轮 bump v3：协议入签名——filetrans 整段
                # 上传（服务端 VAD）与 v2 短块语义不同，不互访缓存。
                {
                    "api_identity": {key:runtime_context.asr_endpoint_snapshot.get(key,'') for key in ('provider','model','url')},
                    "speaker_strategy":getattr(runtime_context,'speaker_source','single'),
                    # v6: turns of several minutes are cut at sentence ends
                    # (the paid answers are kept, so nothing is asked again).
                    "api_timing": "request_scoped_360s_v6_sentences" if fast_mai else "request_scoped_180s_v4",
                    "api_protocol": str(
                        runtime_context.asr_endpoint_snapshot.get(
                            "protocol",
                            "dashscope_multimodal",
                        )
                    ),
                    **_cloud_hint_signature(runtime_context, legacy),
                }
                if primary_backend == "api"
                else {}
            ),
        }
        if primary_backend != 'api' or fast_mai or not regions:
            return signature
        from twobyteasr.recognition.asr import api_uploads_whole_file
        if (not api_uploads_whole_file(runtime_context.asr_endpoint_snapshot)
                or not all(isinstance(row, dict) and 'start' in row and 'end' in row for row in regions)):
            return signature
        intervals = [{key: row[key] for key in ('start', 'end')} for row in regions]
        if intervals != regions:
            from twobyteasr.recognition.cache import cached_stage_is_valid
            recovery = (runtime_context.recognition_snapshot or {}).get('language_recovery_policy') or {}
            if recovery.get('force_cloud') or recovery.get('reuse_candidates'):
                return signature
            cache_dir = (cache_context or {}).get('cache_dir')
            if cache_dir and cache_context.get('identity') and os.path.isfile(os.path.join(cache_dir, 'primary_api.json')):
                if cached_stage_is_valid('primary_api', cache_context, signature):
                    return signature
            signature['vad'] = intervals
        return signature

    # [] = run the cloud stage without its cache lookup and store the rows
    # here; set only when VAD runs beside a whole-file upload (2026-10-22).
    deferred_primary_cache = None

    def run_moss_stage():
        if (runtime_context.recognition_snapshot.get('language_recovery_policy') or {}).get('reuse_candidates'):
            from twobyteasr.recognition.candidate_reprocess import replay_rows
            rows = replay_rows(shared_audio, runtime_context)
            return dict(segments=rows, references=rows, primary_backend=primary_backend, cloud_gaps=[])
        audit_branch(primary_backend)
        if primary_backend != "moss":
            legacy.record_run_event('MODEL_PLANNED', model_id=primary_backend,
                role='primary_transcription', backend=primary_backend,
                execution='planned_may_reuse_cache', loaded=None)
            api_primary_label = "在线 ASR API 主力转写"
            if primary_backend == "api":
                try:
                    from twobyteasr.providers.llm_config import (
                        asr_api_display,
                        qwen_asr_endpoint_from_settings,
                    )

                    api_primary_label = (
                        f"在线 ASR API 主力转写（"
                        f"{asr_api_display(qwen_asr_endpoint_from_settings(getattr(legacy, 'RUNTIME_SETTINGS', {}) or {}))}）"
                    )
                except Exception:
                    pass
            labels = {
                "firered": "FireRedASR2-AED 主力转写",
                "qwen_local": "Qwen3-ASR 本地主力转写",
                "whisper_turbo": "Whisper 主力转写",
                "sensevoice": "SenseVoice 主力转写",
                "paraformer": "Paraformer 主力转写",
                "funasr_nano": "Fun-ASR Nano 主力转写",
                "haas_ja": "Haas-ja-v1.0 主力转写",
                "cohere_transcribe": "Cohere Transcribe 2 主力转写",
                "cohere_transcribe_nano": "Cohere Transcribe 2 Nano 主力转写",
                "api": api_primary_label,
            }
            resources = {
                "api": "网络 API",
                "whisper_turbo": "GPU/CPU",
                "sensevoice": "GPU/CPU",
                "paraformer": "GPU/CPU",
                "funasr_nano": "GPU/CPU",
                "haas_ja": "GPU/CPU",
                "cohere_transcribe": "GPU/CPU",
                "cohere_transcribe_nano": "GPU/CPU",
            }
            if local_stream:
                references = local_live.transcribe(long_pipeline)
            elif incremental_primary_rows:
                # Adjacent chunks share 0.5 s of audio; overlapping rows let a
                # time sort interleave their characters (2026-10-21 report).
                from twobyteasr.recognition.incremental_asr import split_chunk_overlaps
                primary_rows, overlap_seams = split_chunk_overlaps(incremental_primary_rows)
                if overlap_seams:
                    legacy.record_run_event(
                        "incremental_chunk_overlap_split",
                        backend=primary_backend,
                        seams=overlap_seams,
                    )
                references = [
                    {
                        "start": float(item["start_ms"]) / 1000.0,
                        "end": float(item["end_ms"]) / 1000.0,
                        "text": str(item["text"]),
                        "source": str(item.get("source") or primary_backend),
                    }
                    for item in primary_rows
                ]
                legacy.record_run_event(
                    "cache_hit",
                    stage=f"primary_{primary_backend}",
                    source="incremental_manifest",
                    chunks=len(references),
                )
            else:
                transcribe = (lambda:live_input.future.result()) if live_input is not None else lambda: with_task_pcm(shared_audio,legacy.transcribe_primary_reference,
                    primary_backend,media_path,speech_regions,shared_audio,audio_seconds)
                if deferred_primary_cache is not None:
                    # VAD runs beside the whole-file upload; the cache entry is
                    # written once VAD is known, under the same key as before.
                    with legacy.capture_review_items() as stage_review_items:
                        references = legacy.run_timed_stage(
                            2,
                            stage_total,
                            labels.get(primary_backend, f"{primary_backend} 主力转写"),
                            resources.get(primary_backend, "GPU"),
                            transcribe,
                        )
                    legacy.extend_review_items(stage_review_items)
                    deferred_primary_cache.extend([references, list(stage_review_items)])
                else:
                    references = legacy.run_timed_stage(
                        2,
                        stage_total,
                        labels.get(primary_backend, f"{primary_backend} 主力转写"),
                        resources.get(primary_backend, "GPU"),
                        lambda: legacy.run_cached_stage(
                            f"primary_{primary_backend}",
                            cache_context,
                            transcribe,
                            # Rows with a content-review gap are not kept: the cloud
                            # job cache answers the next run, so pieces sent again
                            # later are never hidden behind this entry (2026-10-24).
                            should_cache=lambda rows: bool(rows) and not any(row.get("cloud_gap") for row in rows),
                            extra_signature=primary_signature(speech_regions),
                        ),
                    )
                if primary_backend in {"sensevoice", "funasr_nano"}:
                    # One row per padded chunk: speech regions closer than both
                    # pads overlap (2026-10-23 report, after incremental
                    # recognition fell back). Split here so cached rows are too.
                    from twobyteasr.recognition.incremental_asr import split_chunk_overlaps
                    references, overlap_seams = split_chunk_overlaps(references, keys=("start", "end"), margin=0.02)
                    if overlap_seams:
                        legacy.record_run_event(
                            "primary_chunk_overlap_split",
                            backend=primary_backend,
                            seams=overlap_seams,
                        )
            # Ranges the cloud's content review stopped come back as markers
            # (2026-10-24); fill_cloud_gaps covers them once VAD is known.
            cloud_gaps = [dict(item["cloud_gap"], start=float(item["start"]), end=float(item["end"]))
                          for item in references if item.get("cloud_gap")]
            references = [item for item in references if not item.get("cloud_gap")]
            payload = {
                "segments": [
                    {
                        **copy.deepcopy(item),
                        "start": float(item["start"]),
                        "end": float(item["end"]),
                        "text": str(item["text"]),
                        "speaker": str(item.get("speaker") or "S00"),
                    }
                    for item in references
                ],
                "references": references,
                "primary_backend": primary_backend,
                "cloud_gaps": cloud_gaps,
            }
            # The real backend already ran (or returned cached rows). This is
            # a result receipt, never evidence that a MOSS worker was started.
            legacy.record_run_event('MODEL_RESULT_AVAILABLE', model_id=primary_backend,
                role='primary_transcription', backend=primary_backend,
                segment_count=len(payload['segments']), loaded=None,
                execution='result_available', worker_start_event='asr_worker_started')
            if mai_stream and long_pipeline is not None and not payload['cloud_gaps']:
                from twobyteasr.subtitle_rules.language_rules import resolve_task_language
                code, basis = resolve_task_language(runtime_context.requested_language,[r['text'] for r in references])
                if code=='zh' and not basis.get('uncertain'):
                    long_pipeline.recording_language=code
                    long_pipeline.submit_recording(payload['segments'])
            return payload
        value = _run_audited_model_stage(
            legacy,
            model_id="moss",
            role="primary_transcription",
            backend="moss",
            media_path=media_path,
            worker=paths.get("moss_worker", ""),
            runtime=paths.get("moss_python", ""),
            runner=lambda: legacy.run_timed_stage(
                2,
                stage_total,
                "MOSS 全局说话人与粗时间转写",
                "独立 Python 3.12 + GPU",
                lambda: legacy.run_cached_stage(
                    "moss",
                    cache_context,
                    lambda: transcribe_moss_global(media_path, shared_audio, legacy, cache_context),
                    should_cache=lambda value: bool(value.get("segments")) and value.get("execution", {}).get("complete", False),
                    decoder=lambda value: _decode_moss_full_context_cache(value, shared_audio, legacy),
                    extra_signature=moss_signature,
                ),
            ),
            selected=True,
        )
        # A reused artifact's original receipt is provenance, not new calls.
        execution = dict(value.get("execution", {}))
        from twobyteasr.recognition import reporting
        report = reporting.active_media_report() or {}
        cache_hit = "moss" in report.get("cache", {}).get("hits", [])
        if cache_hit:
            execution = _moss_cache_reuse_receipt(value.get("execution", {}))
        legacy.record_run_event("moss_full_context_result", **execution)
        return value

    def run_vad_stage():
        if live_input is not None and live_input.graph is not None:
            regions = legacy.run_timed_stage(3,stage_total,'FireRedVAD 分片人声安全检查','CPU',live_input.vad_regions)
            if long_pipeline is not None:
                long_pipeline.set_vad(regions)
            return regions
        audit_branch("vad")
        use_firered_vad = primary_backend == "moss" or (
            os.path.isdir(paths["firered_vad"]) and _main_runtime_available())
        if not use_firered_vad and os.path.isdir(paths["firered_vad"]):
            legacy.record_run_event("vad_backend_selected", backend="lightweight_vad",
                                    reason="main_runtime_missing")

        from twobyteasr.recognition.vad import (ALGORITHM, selected_detection, encode, decode, cacheable, quiet_gain_db)
        from twobyteasr.recognition.asr import _raise_if_queue_cancelled
        requested = 'firered_vad' if use_firered_vad else 'lightweight_vad'
        # Only a very quiet recording gets a new cache key; every other keeps its own.
        gain = quiet_gain_db(shared_audio) if use_firered_vad else 0.0
        def detect_selected_vad():
            return selected_detection(lambda: detect_firered_vad(shared_audio, legacy),
                lambda: detect_lightweight_vad(shared_audio, legacy), requested=requested,
                duration=len(shared_audio)/legacy.AUDIO_SAMPLE_RATE, check=_raise_if_queue_cancelled,
                event=legacy.record_run_event)

        vad_result = legacy.run_timed_stage(3, stage_total, '人声区间检测', 'CPU',
            lambda: legacy.run_cached_stage(requested, cache_context, detect_selected_vad,
                encoder=encode, decoder=decode, should_cache=cacheable,
                extra_signature=dict(algorithm_version=ALGORITHM, requested_backend=requested,
                    model=_path_signature(paths['firered_vad']) if use_firered_vad else '',
                    sample_rate=legacy.AUDIO_SAMPLE_RATE, **({'quiet_gain_db': gain} if gain else {}))))
        legacy.record_run_event('vad_execution', **vad_result.execution)
        if long_pipeline is not None:
            long_pipeline.set_vad(vad_result)
        return vad_result

    def run_firered_stage():
        audit_branch("firered")
        timeline_backend = str(getattr(legacy, "FIRERED_ASR_BACKEND", "local"))
        requested_aligner_backend = timeline_backend
        if timeline_backend in {"qwen_ultra_aligner", "qwen_ultra_head"}:
            timeline_backend = "qwen_aligner"
        if timeline_backend == "mlx_qwen_aligner":
            # Same aligner and receipts; run_qwen_aligner_worker routes it to MLX.
            timeline_backend = "qwen_aligner"
        # 2026-10-19: experimental Montreal Forced Aligner. Same jobs and rows;
        # run_qwen_aligner_worker hands Chinese and Japanese jobs to MFA, other
        # languages stay with Qwen3-ForcedAligner.
        mfa_selected = timeline_backend == "mfa_aligner"
        if mfa_selected:
            timeline_backend = "qwen_aligner"
        # 2026-12-08: Cohere Transcribe 2's alignment heads, Japanese only. Same
        # jobs and rows; other languages stay with Qwen3-ForcedAligner.
        cohere_selected = timeline_backend in {"cohere_aligner", "cohere_aligner_nano"}
        if cohere_selected:
            timeline_backend = "qwen_aligner"
        from twobyteasr.subtitle_rules.language_rules import EN as _EN, JA as _JA, KO as _KO, supports as _supports
        from twobyteasr.subtitle_rules.european_text import ENGLISH_NAMES as _EU_NAMES, LABELS as _EU_LABELS
        task_language = getattr(runtime_context, "task_language", "")
        # Japanese, (2026-10-14) English and (2026-10-19) Korean audio is aligned to its own transcript.
        aligned = {_JA: ("Japanese", "japanese_audio", "日语", "日文转写", "日语字词时间轴"),
                   _EN: ("English", "english_audio", "英语", "英文转写", "英语单词时间轴"),
                   _KO: ("Korean", "korean_audio", "韩语", "韩文转写", "韩语字词时间轴"),
                   # 2026-10-19: Spanish, German, French, Portuguese, Italian, Russian.
                   **{code: (name, f"{name.lower()}_audio", _EU_LABELS[code], f"{_EU_LABELS[code]}转写",
                             f"{_EU_LABELS[code]}单词时间轴") for code, name in _EU_NAMES.items()}}.get(task_language)
        if timeline_backend == 'haas_native':
            legacy.record_run_event('timeline_uses_primary_native', backend='haas_ja', precision='token')
            return []
        if aligned and timeline_backend != "off":
            # FireRed/Paraformer/Whisper-as-timeline are Chinese timing tools here.
            language_name, reason, spoken, transcript, stage_label = aligned
            if timeline_backend != "qwen_aligner":
                supported = _supports({"local": "firered_aed"}.get(timeline_backend, timeline_backend), "align", task_language)
                legacy.record_run_event("timeline_backend_rerouted", requested=timeline_backend,
                                        selected="qwen_aligner", reason=reason,
                                        **({"requested_supports_japanese": supported} if task_language == _JA
                                           else {"requested_supports_language": supported}))
                print(f"   [语言] {spoken}音频不送 {timeline_backend}，改用 Qwen3-ForcedAligner 对齐{transcript}。")
            elif mfa_selected and task_language != _JA:
                legacy.record_run_event("timeline_backend_rerouted", requested="mfa_aligner",
                                        selected="qwen_aligner", reason=reason, requested_supports_language=False)
                print(f"   [语言] MFA（实验）只对齐中文与日语，{spoken}改用 Qwen3-ForcedAligner 对齐{transcript}。")
            elif cohere_selected and task_language != _JA:
                legacy.record_run_event("timeline_backend_rerouted", requested=requested_aligner_backend,
                                        selected="qwen_aligner", reason=reason, requested_supports_language=False)
                print(f"   [语言] Cohere Transcribe 2 对齐目前只用于日语，{spoken}改用 Qwen3-ForcedAligner 对齐{transcript}。")
            timeline_backend = "qwen_aligner"
            use_mfa = mfa_selected and task_language == _JA
            use_cohere = cohere_selected and task_language == _JA
            if use_mfa:
                from twobyteasr.recognition import mfa_aligner as _mfa
            if use_cohere:
                from twobyteasr.recognition import cohere_backend as _cohere
            return _run_audited_model_stage(
                legacy, model_id="mfa_aligner" if use_mfa else requested_aligner_backend if use_cohere else requested_aligner_backend if requested_aligner_backend in {"qwen_ultra_aligner", "qwen_ultra_head"} else "qwen_aligner", role="timeline_alignment",
                backend="mfa_aligner" if use_mfa else requested_aligner_backend if use_cohere else requested_aligner_backend if requested_aligner_backend in {"qwen_ultra_aligner", "qwen_ultra_head"} else timeline_backend, media_path=media_path,
                worker=_mfa.WORKER if use_mfa else _cohere.WORKER if use_cohere else paths["qwen_aligner_worker"],
                runtime=str(_mfa.runtime_python() or "") if use_mfa else str(_cohere.runtime_python() or "") if use_cohere else paths["main_python"],
                runner=lambda: legacy.run_timed_stage(
                    4, stage_total, f"{'MFA（实验）' if use_mfa else 'Cohere Transcribe 2' if use_cohere else 'Qwen3 ForcedAligner'} {stage_label}",
                    "CPU" if use_mfa else "GPU",
                    lambda: canonical_result_from_segments(
                        legacy.transcribe_qwen_aligner_reference(
                            shared_audio, moss_payload.get("segments", []), language=language_name,
                            evidence_dir=timing_evidence_root),
                        producer="qwen_aligner_worker", consumer="firered_stage", backend="qwen_aligner",
                        language=task_language, allow_empty=True)),
                selected=True, allow_failure=True)
        if timeline_backend == "off":
            print("   [分析稿] 未选择独立时间轴模型，沿用主力 ASR 粗时间。")
            return _run_audited_model_stage(
                legacy,
                model_id="firered",
                role="timeline_alignment",
                backend=timeline_backend,
                media_path=media_path,
                worker="",
                runtime="",
                runner=lambda: [],
                selected=False,
                skip_reason="timeline_backend_off",
            )
        primary_references = moss_payload.get("references", [])
        if timeline_backend == "local" and primary_backend == "firered":
            from twobyteasr.recognition.firered_pause import primary_clock
            return _run_audited_model_stage(
                legacy,
                model_id="firered",
                role="timeline_alignment",
                backend=timeline_backend,
                media_path=media_path,
                worker=str(getattr(legacy, "FIRERED_SOURCE_DIR", "") or ""),
                runtime=str(getattr(legacy, "FIRERED_MODEL_DIR", "") or ""),
                runner=lambda: canonical_result_from_segments(
                    primary_clock(primary_references),
                    producer="primary_firered_reference",
                    consumer="firered_stage",
                    backend="firered", allow_empty=True,
                ),
                selected=True,
                allow_failure=True,
            )
        if timeline_backend == "paraformer" and primary_backend == "paraformer":
            return _run_audited_model_stage(
                legacy,
                model_id="paraformer",
                role="timeline_alignment",
                backend=timeline_backend,
                media_path=media_path,
                worker="",
                runtime=str(legacy.resolve_funasr_local_source("paraformer")),
                runner=lambda: canonical_result_from_segments(
                    [token for item in primary_references for token in item.get("tokens", [])],
                    producer="primary_paraformer_reference",
                    consumer="firered_stage",
                    backend="paraformer",
                ),
                selected=True,
                allow_failure=True,
            )
        if timeline_backend == "whisper_turbo" and primary_backend == "whisper_turbo":
            return _run_audited_model_stage(
                legacy,
                model_id="whisper-turbo",
                role="timeline_alignment",
                backend=timeline_backend,
                media_path=media_path,
                worker="",
                runtime=str(legacy.resolve_whisper_local_source()),
                runner=lambda: canonical_result_from_segments(
                    legacy.reference_chunks_to_timeline_tokens(
                        primary_references, source="whisper-timeline"
                    ),
                    producer="primary_whisper_reference",
                    consumer="firered_stage",
                    backend="whisper-turbo",
                ),
                selected=True,
                allow_failure=True,
            )
        if cohere_selected:
            # Chinese or automatic language: Cohere's aligner is offered for Japanese only.
            legacy.record_run_event("timeline_backend_rerouted", requested=requested_aligner_backend,
                                    selected="qwen_aligner", reason="not_japanese_audio",
                                    requested_supports_language=False)
            print("   [语言] Cohere Transcribe 2 对齐目前只用于日语，这次改用 Qwen3-ForcedAligner 对齐。")
        stage_label = (
            ("MFA（实验）中文字词时间轴" if mfa_selected else "Qwen3 ForcedAligner 字词时间轴")
            if timeline_backend == "qwen_aligner"
            else (
                "Whisper 多语种字幕时间轴"
                if timeline_backend == "whisper_turbo"
                else "Paraformer 中文字幕时间轴"
                if timeline_backend == "paraformer"
                else "FireRedASR2-AED 独立文字证据"
            )
        )
        if timeline_backend=="local" and review_plan is not None and review_plan.mode=='gap_only' and not review_plan.windows:
            from twobyteasr.recognition.firered_api_review import sparse_result
            empty=sparse_result({'results':[]},[])
            empty['metadata'].update(worker_completed=False,no_gaps=True)
            legacy.record_run_event('MODEL_SKIPPED',model_id='firered',role='gap_review',
                                    reason='complete_api_coverage',execution='skipped')
            legacy.record_run_event('firered_review_completed',mode='gap_only',full_grid_windows=len(list(full_grid(audio_seconds))),
                                    scheduled_windows=0,computed_windows=0,silent_windows=0,reused_windows=0,avoided_input_windows=len(list(full_grid(audio_seconds))))
            return empty
        if timeline_backend == "local":
            legacy.record_run_event("CACHE_REJECTED", stage="firered", reason="real_execution_required")
        # The environment gate checks the selected backend's own files. Before
        # 2026-10-14 every non-FireRed timeline was gated on FireRed's source
        # and model folders, so a computer without FireRed (no NVIDIA GPU, or a
        # Mac with MLX) never ran the Qwen3 aligner: no word timing at all.
        if timeline_backend == "local":
            gate_worker, gate_runtime = paths["firered_worker"], paths["main_python"]
        elif timeline_backend == "qwen_aligner" and mfa_selected:
            from twobyteasr.recognition import mfa_aligner as _mfa
            # Empty when the runtime or the Chinese models are missing: the runner reports 缺少对齐模型.
            gate_runtime = str(_mfa.runtime_python() or "") if _mfa.model_dir("Chinese") else ""
            gate_worker = ""
        elif timeline_backend == "qwen_aligner":
            if str(getattr(legacy, "FIRERED_ASR_BACKEND", "")) == "mlx_qwen_aligner":
                from twobyteasr.recognition.mlx_backend import ALIGNER_KEY as _MLX_ALIGNER, model_dir as _mlx_model_dir
                gate_runtime = str(_mlx_model_dir(_MLX_ALIGNER) or "")
            else:
                gate_runtime = str(legacy.resolve_qwen_aligner_local_source() or "")
            # Empty when not installed: the runner then reports 缺少对齐模型.
            gate_worker = ""
        else:
            gate_worker = gate_runtime = ""

        def recognize_timeline():
            # Reusing primary words already returns an ASRResult above. The
            # independent Whisper and Paraformer adapters return flat tokens.
            # Normalize here, before auditing, and keep the Stage 5 gate strict.
            if timeline_backend == "qwen_aligner":
                return canonical_result_from_segments(
                    legacy.transcribe_qwen_aligner_reference(
                        shared_audio, moss_payload.get("segments", []), evidence_dir=timing_evidence_root),
                    producer="qwen_aligner_worker", consumer="firered_stage",
                    backend="qwen_aligner", allow_empty=True)
            if timeline_backend == "whisper_turbo":
                chunks = legacy.transcribe_whisper_reference(media_path, speech_regions, shared_audio)
                return canonical_result_from_segments(
                    legacy.reference_chunks_to_timeline_tokens(chunks, source="whisper-timeline"),
                    producer="independent_whisper_reference", consumer="firered_stage",
                    backend="whisper-turbo", allow_empty=True)
            if timeline_backend == "paraformer":
                return canonical_result_from_segments(
                    legacy.transcribe_paraformer_timeline(shared_audio),
                    producer="independent_paraformer_reference", consumer="firered_stage",
                    backend="paraformer", allow_empty=True)
            return with_task_pcm(
                shared_audio, legacy.transcribe_firered_reference, shared_audio, audio_seconds,
                speech_regions=None if independent_acoustic_lanes else speech_regions,
                **({"review_plan": review_plan} if review_plan is not None and review_plan.mode == "gap_only" else {}),
                **({"beam_size": 1} if mai_independent_cache and
                   os.environ.get("TWOBYTEASR_MAI_EVIDENCE_BEAM_SIZE") == "1" else {}))

        return _run_audited_model_stage(
            legacy,
            model_id="mfa_aligner" if mfa_selected else requested_aligner_backend if requested_aligner_backend in {"qwen_ultra_aligner", "qwen_ultra_head"} else "firered" if timeline_backend == "local" else timeline_backend,
            role="independent_text_and_timing" if timeline_backend == "local" else "timeline_alignment",
            backend="mfa_aligner" if mfa_selected else requested_aligner_backend if requested_aligner_backend in {"qwen_ultra_aligner", "qwen_ultra_head"} else timeline_backend,
            media_path=media_path,
            worker=gate_worker,
            runtime=gate_runtime,
            runner=lambda: legacy.run_timed_stage(
                4,
                stage_total,
                stage_label,
                "CPU" if mfa_selected else "GPU",
                recognize_timeline,
            ),
            selected=True,
            allow_failure=True,
            # The probe exists only for FireRed. (Before 2026-10-13 the
            # conditional sat inside the lambda, so every other timeline
            # backend got a probe returning None -> "probe_failed" and the
            # Qwen3-ForcedAligner timeline never ran for non-Japanese tasks.)
            environment_probe=(
                (lambda: legacy.probe_firered_environment(
                    paths["main_python"], str(getattr(legacy, "FIRERED_MODEL_DIR", "") or ""), paths["firered_source"]
                ))
                if timeline_backend == "local" else None
            ),
        )

    from twobyteasr.recognition.firered_api_review import requested as gap_review_requested,plan_review,full_grid,packed_windows
    review_settings=getattr(runtime_context,'asr_settings_snapshot',None) or getattr(legacy,'RUNTIME_SETTINGS',{}) or {}
    gap_requested=gap_review_requested(review_settings,primary_backend,legacy.FIRERED_ASR_BACKEND) and legacy.USE_FIRERED_BOUNDARY_REFINEMENT
    review_plan=None
    no_word_clock_full_pass=False
    firered_early = None
    api_overlap = False
    from twobyteasr.subtitle_rules.language_rules import ZH, normalize_language
    requested = normalize_language(runtime_context.requested_language)
    early_chinese_timeline = requested == ZH or (requested == "auto" and audio_seconds >= 90)
    from twobyteasr.recognition.pipeline_runtime import is_remote_asr_endpoint
    asr_endpoint = runtime_context.asr_endpoint_snapshot or {}
    if primary_backend == 'api' and not asr_endpoint and (legacy.PARALLEL_CPU_VAD or legacy.PARALLEL_GPU_ASR):
        from twobyteasr.providers.llm_config import qwen_asr_endpoint_from_settings
        asr_endpoint = qwen_asr_endpoint_from_settings(getattr(legacy, 'RUNTIME_SETTINGS', {}) or {})
    if gap_requested:
        # A model that returns sentence times only can never give the gap-only
        # plan its word clock: the full pass is certain, so it does not wait
        # for the answer (2026-12-07, MOSS Pro: 103 s of idle GPU).
        from twobyteasr.recognition.firered_api_review import provider_word_clock_expected
        if not provider_word_clock_expected(asr_endpoint):
            gap_requested=False
            no_word_clock_full_pass=True
    if (not gap_requested and primary_backend == "api" and is_remote_asr_endpoint(asr_endpoint.get('url')) and legacy.PARALLEL_GPU_ASR
            and legacy.USE_FIRERED_BOUNDARY_REFINEMENT and legacy.FIRERED_ASR_BACKEND == "local"
            and early_chinese_timeline):
        from twobyteasr.recognition.asr_progress import api_local_admission
        admission = api_local_admission(_gpu_runtime_snapshot(), audio_bytes=getattr(shared_audio, "nbytes", 0))
        legacy.record_run_event("api_local_admission", **admission)
        api_overlap = admission["admitted"]
        if not api_overlap and long_pipeline is not None and str(legacy.FIRERED_ASR_BACKEND)=='local':
            long_pipeline.close()
            runtime_context.long_pipeline=None
            long_pipeline=None
            legacy.record_run_event('long_pipeline_resource_fallback',reason='local_acoustic_admission_denied')
    # 2026-10-22 (user report, MOSS Pro, 24-minute anime): VAD ran 26 s before
    # the upload started, although a whole-file upload never reads it. When
    # the cloud has to run anyway (no cache entry for this file yet), VAD runs
    # beside it and the entry is written afterwards with the usual VAD key.
    from twobyteasr.providers.mai_transcribe import uses_fast_requests
    mai_independent_cache = primary_backend == "api" and uses_fast_requests(asr_endpoint)
    overlap_vad = False
    if primary_backend == "api" and legacy.PARALLEL_CPU_VAD and not incremental_primary_rows:
        try:
            from twobyteasr.recognition.asr import api_uploads_whole_file
            overlap_vad = api_uploads_whole_file(asr_endpoint)
            cached_primary_exists = os.path.exists(
                os.path.join(str((cache_context or {}).get("cache_dir") or ""), f"primary_{primary_backend}.json"))
            overlap_vad = overlap_vad and (mai_independent_cache or not cached_primary_exists)
        except Exception:  # noqa: BLE001 - unknown endpoint or cache: keep the serial order
            overlap_vad = False
    # Sparse evidence depends on both the final primary word clock and VAD.
    existing_vad=bool((cache_context or {}).get('cache_dir') and Path(cache_context['cache_dir'],'firered_vad.json').is_file())
    independent_acoustic_lanes = overlap_vad and mai_independent_cache and api_overlap and not existing_vad
    if overlap_vad:
        speech_regions = None
        if not mai_independent_cache:
            deferred_primary_cache = []
    if api_overlap:
        moss_payload = {}
        def firered_with_receipts():
            result=None
            try:
                result=run_firered_stage()
                return result
            finally:
                if long_pipeline is not None:long_pipeline.finish_timeline(result)
        def prepare_regions():
            nonlocal speech_regions
            regions = run_vad_stage()
            speech_regions = regions
            return regions

        legacy.record_run_event("local_stages_parallel",
            stages=["primary_api", "firered", "firered_vad"] if independent_acoustic_lanes else ["primary_api", "firered"],
            vad_dependency="coverage_only" if independent_acoustic_lanes else "before_aed",
            whole_file=overlap_vad, max_workers=3 if independent_acoustic_lanes else 2)
        moss_payload, speech_regions, firered_early = run_cloud_acoustic_lanes(
            legacy, run_moss_stage, prepare_regions, firered_with_receipts,
            whole_file=overlap_vad, cancel_poll=_parallel_cancel_poll,
            evidence_requires_vad=not independent_acoustic_lanes)
    elif overlap_vad:
        legacy.record_run_event("local_stages_parallel", stages=["primary_api", "firered_vad"])
        parallel_results = run_parallel_stages(
            legacy,
            {"primary": run_moss_stage, "vad": run_vad_stage},
            thread_name_prefix="api-vad",
            cancel_poll=_parallel_cancel_poll,
        )
        moss_payload = parallel_results["primary"]
        speech_regions = parallel_results["vad"]
    elif legacy.PARALLEL_CPU_VAD and primary_backend == "moss":
        print("   [并行加速] FireRedVAD 与 MOSS 同时运行。")
        legacy.record_run_event("local_stages_parallel", stages=["moss", "firered_vad"])
        parallel_results = run_parallel_stages(
            legacy,
            {"moss": run_moss_stage, "vad": run_vad_stage},
            thread_name_prefix="moss-vad",
            cancel_poll=_parallel_cancel_poll,
        )
        moss_payload = parallel_results["moss"]
        speech_regions = parallel_results["vad"]
    else:
        if primary_backend == "moss":
            moss_payload = run_moss_stage()
            speech_regions = run_vad_stage()
        else:
            speech_regions = run_vad_stage()
            moss_payload = run_moss_stage()
    if deferred_primary_cache:
        rows, primary_review_items = deferred_primary_cache
        if rows and not any(row.get("cloud_gap") for row in rows):
            from twobyteasr.recognition.cache import store_cached_stage_value
            try:
                store_cached_stage_value(f"primary_{primary_backend}", cache_context, rows,
                                         extra_signature=primary_signature(speech_regions),
                                         review_items=primary_review_items)
            except Exception as exc:  # noqa: BLE001 - a missing cache entry only costs a later re-upload
                legacy.record_run_event("cache_write_failed", stage=f"primary_{primary_backend}", error=str(exc)[:300])
    if long_pipeline is not None and not mai_stream:
        moss_payload = long_pipeline.ensure_primary(moss_payload)
    provider_gaps = moss_payload.get('cloud_gaps') or []
    moss_payload['provider_empty_windows'] = [gap for gap in provider_gaps if gap.get('reason') == 'provider_no_words']
    moss_payload['cloud_gaps'] = [gap for gap in provider_gaps if gap.get('reason') != 'provider_no_words']
    if moss_payload['cloud_gaps']:
        # The cloud's content review stopped part of the audio (2026-10-24):
        # an installed local primary model recognizes those ranges.
        from twobyteasr.recognition.cloud_gap_fill import fill_cloud_gaps
        fill_cloud_gaps(legacy, moss_payload, media_path=media_path, shared_audio=shared_audio,
                        speech_regions=speech_regions, audio_seconds=audio_seconds, cache_context=cache_context,
                        requested_language=getattr(runtime_context, "requested_language", "auto"),
                        stage_total=stage_total,
                        moss_runner=lambda audio: transcribe_moss_global(media_path, audio, legacy, cache_context,
                                                                        window_recovery=False))
    early_gap_language=requested
    if gap_requested and requested=='auto':
        from twobyteasr.subtitle_rules.language_rules import resolve_task_language
        detected,basis=resolve_task_language('auto',[r.get('text') or '' for r in moss_payload.get('segments',())],
            asr_detected=(moss_payload.get('metadata') or {}).get('detected_language') or moss_payload.get('language'))
        early_gap_language=detected if not basis.get('uncertain') else ''
    if gap_requested and early_gap_language==ZH:
        review_plan=plan_review(review_settings,primary_backend,legacy.FIRERED_ASR_BACKEND,
                                moss_payload.get('segments',()),speech_regions,audio_seconds)
    if legacy.FIRERED_ASR_BACKEND=='local' and legacy.USE_FIRERED_BOUNDARY_REFINEMENT and early_gap_language in (ZH,'auto'):
        legacy.record_run_event('firered_review_policy',full_pass_for_api=review_settings.get('switches',{}).get('firered_full_pass_for_api',False),
                primary=primary_backend,backend=legacy.FIRERED_ASR_BACKEND,mode=review_plan.mode if review_plan else 'full',
                reason=review_plan.reason if review_plan else 'missing_provider_word_clock' if no_word_clock_full_pass else 'full_pass',
                started_beside_primary=bool(api_overlap),full_grid_windows=len(list(full_grid(audio_seconds))),
                gap_count=len(review_plan.gaps) if review_plan else 0,
                scheduled_gap_windows=len(packed_windows(review_plan)) if review_plan and review_plan.mode=='gap_only' else None)
    if gap_requested and early_gap_language==ZH:
        if mai_stream and long_pipeline is not None and review_plan is not None:
            long_pipeline.set_sparse_plan(review_plan)
        firered_early=run_firered_stage()
        if long_pipeline is not None and not (mai_stream and review_plan is not None and review_plan.mode=='gap_only'):
            long_pipeline.finish_timeline(firered_early)
    from twobyteasr.recognition.speech_coverage import audit_primary, checkpoint as coverage_checkpoint
    def recover_coverage_range(start, end):
        _parallel_cancel_poll()
        if primary_backend == 'moss':
            recovery_context = dict(cache_context, cache_dir=str(Path(cache_context['cache_dir']) /
                                    'speech-recovery' / f'{round(start*16000)}-{round(end*16000)}'))
            recovered = transcribe_moss_global(media_path,
                shared_audio[round(start*16000):round(end*16000)], legacy, recovery_context, window_recovery=False)
            return [dict(row, start=start+float(row['start']), end=start+float(row['end']),
                         speaker=f"RECOVERY_{round(start*16000)}_{row.get('speaker', 'UNKNOWN')}")
                    for row in recovered.get('segments', [])]
        from twobyteasr.recognition.speech_coverage import transcribe_recovery_window
        return transcribe_recovery_window(primary_backend, media_path, shared_audio, start, end,
            cache_context, runtime_context, legacy)
    from twobyteasr.providers.mai_transcribe import is_mai_endpoint
    # 2026-12-07 (13-minute report: three short MOSS Pro gaps ran one after another,
    # 19.2 s): every online primary recovers independent one-window gaps together.
    # MAI sends plain HTTP requests; the others start one worker process per window.
    recover_coverage_range.parallel_gaps = primary_backend == "api"
    recover_coverage_range.parallel_gap_workers = 6 if is_mai_endpoint(asr_endpoint) else 3
    # 2026-11-19: FireRed ran beside an online primary and already finished.
    # Its words corroborate VAD-only gaps (an API response that stopped 25 s
    # before the end left the tail without subtitles) and fill what the
    # primary retry does not recover; Chinese or undecided language only.
    independent_tokens = []
    from twobyteasr.recognition.speaker_strategy import speakers_turned_off
    one_speaker_lane = speakers_turned_off(runtime_context.asr_settings_snapshot or legacy.RUNTIME_SETTINGS)
    requested_language = str(getattr(runtime_context, "requested_language", "") or "auto")
    use_chinese_evidence = normalize_language(requested_language) == ZH
    if firered_early and requested == "auto":
        from twobyteasr.subtitle_rules.language_rules import resolve_task_language
        observed, basis = resolve_task_language(requested_language,
            [row.get("text") or "" for row in moss_payload.get("segments", [])],
            asr_detected=(moss_payload.get("metadata") or {}).get("detected_language") or moss_payload.get("language"))
        use_chinese_evidence = observed == ZH and not basis.get("uncertain")
    if firered_early and primary_backend != "firered" and use_chinese_evidence:
        try:
            independent_tokens = _flatten_firered_stage5_result(firered_early)
        except Exception as exc:  # noqa: BLE001 - evidence only; the stage 5 boundary reports schema errors
            legacy.record_run_event("independent_gap_evidence_skipped", backend="firered", error=str(exc)[:300])
    if primary_backend == "api":
        from twobyteasr.recognition.recording_corrections import prepare_filetrans
        prepare_filetrans(moss_payload)
    audit_primary(moss_payload, speech_regions, runtime_context, duration=audio_seconds, legacy=legacy,
                  runner=None if review_plan and review_plan.mode=='gap_only' else recover_coverage_range, source=primary_backend,
                  independent=independent_tokens, fill_independent=bool(independent_tokens))
    if independent_tokens:
        # Sparse evidence reaching this stage has already been restricted to VAD gaps.
        # 2026-11-20: a second voice under one primary speaker's line (a
        # streamer over a trailer) has text in FireRed only; time coverage
        # cannot see it because that time already has text.
        from twobyteasr.recognition.overlap_fill import add_overlap_rows
        try:
            add_overlap_rows(runtime_context.speech_coverage, moss_payload, independent_tokens, legacy,
                             insert=not one_speaker_lane)
        except Exception as exc:  # noqa: BLE001 - optional evidence; the primary text stands
            legacy.record_run_event("overlap_speech_fill_skipped", error=str(exc)[:300])
    # A missing early AED grid can still be checked once against a short
    # native-word tail. Never turn on a disabled model or a remote service.
    can_check_tail = (one_speaker_lane and getattr(runtime_context, "recognition_purpose", "final") == "final"
                      and getattr(legacy, "FIRERED_ASR_BACKEND", "") == "local"
                      and getattr(legacy, "USE_FIRERED_BOUNDARY_REFINEMENT", False))
    if primary_backend == 'api' and use_chinese_evidence and (independent_tokens or can_check_tail):
        from twobyteasr.recognition.recording_foreground import audit_recording
        audit_recording(moss_payload, independent_tokens, shared_audio, runtime_context, legacy,
                        single_lane=one_speaker_lane, cancel=_parallel_cancel_poll, sound=firered_early)
    if one_speaker_lane:
        from twobyteasr.recognition.speech_coverage import fold_recovery_lanes
        legacy.record_run_event("recovery_lanes_folded", rows=fold_recovery_lanes(moss_payload),
                                reason="speakers_turned_off")
    else:
        from twobyteasr.recognition.speech_coverage import fold_enclosed_recovery
        if enclosed := fold_enclosed_recovery(moss_payload):
            legacy.record_run_event("recovery_lanes_folded", rows=enclosed, reason="inside_one_sentence")
    stage_index = 3

    # The language this task runs with: a manual choice, otherwise the kana
    # share of the primary transcript (kanji alone never mean Chinese).
    from twobyteasr.subtitle_rules.language_rules import JA as _JA
    from twobyteasr.recognition.language_decision import bind,validate_rows
    validate_rows(moss_payload,len(shared_audio)/16000)
    task_language, language_evidence = bind(
        runtime_context,
        # FireRed gap-fill rows are Chinese evidence, not the primary's language.
        [str(row.get("text") or "") for row in moss_payload.get("segments", [])
         if row.get("source") != "firered-gap-fill"],
        asr_detected=(moss_payload.get("metadata") or {}).get("detected_language") or moss_payload.get("language"),
    )
    runtime_context.task_language = task_language
    runtime_context.language_evidence = language_evidence
    legacy.TASK_LANGUAGE = task_language
    legacy.record_run_event("TASK_LANGUAGE", language=task_language, **language_evidence)
    from twobyteasr.recognition.language_guard import (
        audit_cues, confirmed_mixed_reading, inspect_primary, probe_source_audio, protect_fusion, run_repair_window,
        settings_policy, snapshot_text, validate_edits,
    )
    guard_policy = settings_policy(runtime_context.asr_settings_snapshot or legacy.RUNTIME_SETTINGS,
                                   runtime_context.requested_language)
    endpoint = runtime_context.asr_endpoint_snapshot or {}
    configured_review = str(getattr(legacy, 'QWEN_ASR_BACKEND', 'off'))
    backup = {'local': 'qwen_local', 'whisper_turbo': 'whisper_turbo', 'sensevoice': 'sensevoice',
              'funasr_nano': 'funasr_nano', 'firered': 'firered', 'firered_llm': 'firered_llm',
              'haas_ja': 'haas_ja' if guard_policy['language'] == 'ja' else None}.get(configured_review)
    if backup == primary_backend:
        backup = None
    repair_primary = primary_backend
    if primary_backend == 'api':
        from twobyteasr.providers.asr_language_control import policy as request_policy
        if not request_policy(endpoint, runtime_context.requested_language)['parameter_sent']:
            repair_primary = None
    if primary_backend == 'moss':
        repair_primary = None  # MOSS has no target-language decode option.
    def guarded_record(kind, **data):
        if kind == 'language_guard_summary':
            runtime_context.language_evidence['language_guard'] = data
        legacy.record_run_event(kind, **data)
    if not (runtime_context.recognition_snapshot.get('language_recovery_policy') or {}).get('reuse_candidates'):
        checked = inspect_primary(moss_payload.get('segments', []), guard_policy, duration=audio_seconds,
            speech=speech_regions, audio=shared_audio,
            acoustic_probe=lambda windows: probe_source_audio(shared_audio, windows, cache_context, legacy),
            confirmed_mixed=lambda row: confirmed_mixed_reading(shared_audio, runtime_context, row),
            primary=repair_primary, backup=backup, event=guarded_record,
            review=lambda *args, **kwargs: legacy.add_review_item(*args, **kwargs),
            runner=lambda model, start, end: run_repair_window(model, media_path, shared_audio, start, end,
                                                               cache_context, runtime_context, legacy))
        if guard_policy['strict']:
            moss_payload.update(segments=checked, references=checked)
    from twobyteasr.recognition.language_diagnostics import audit_primary_language
    language_audit = audit_primary_language(moss_payload.get('segments', []), runtime_context, legacy)
    from twobyteasr.recognition.transcript_acceptance import gate_primary
    moss_payload = gate_primary(moss_payload, shared_audio, runtime_context, legacy, cache_context, language_audit)
    coverage_checkpoint(runtime_context.speech_coverage, 'language_acceptance', moss_payload.get('segments', []))
    if not moss_payload.get('segments') and any(r.get('status') != 'accepted'
            for r in runtime_context.transcript_acceptance.get('ranges', [])):
        # A remote SUCCESS can contain no accepted transcript. Save an empty
        # but actionable project with the rejected ranges instead of aligning
        # the wrong text or hiding the gap as a complete result.
        return complete_media_run(cues=[], segments=[], file_index=file_index, file_total=file_total,
            started=started, audio_seconds=audio_seconds, txt_path=txt_path, srt_path=srt_path,
            stage_index=stage_total, stage_total=stage_total, legacy=legacy, runtime_context=runtime_context,
            include_srt=False, model_statuses=_model_stage_summary(legacy))
    from twobyteasr.subtitle_rules.european_text import LABELS as _EU_LABELS
    from twobyteasr.subtitle_rules.segmentation_profiles import profile_for
    print(f"   [语言] 本任务按{ {'zh': '中文', 'ja': '日语', 'en': '英语', 'ko': '韩语', **_EU_LABELS}.get(task_language, profile_for(task_language).name) }处理"
          f"（{language_evidence.get('decided_by')}，假名占比 {language_evidence.get('kana_share', 0):.0%}）。")
    if task_language not in ("zh", "") and firered_early is not None:
        # The overlapped FireRed run started before the language was known.
        legacy.record_run_event("timeline_result_discarded", backend="firered",
                                reason={_JA: "japanese_audio", "en": "english_audio"}.get(task_language,
                                                                                          f"{task_language}_audio"))
        firered_early = None
        if independent_tokens:
            from twobyteasr.recognition.speech_coverage import discard_independent_fill
            discard_independent_fill(runtime_context.speech_coverage, moss_payload)
            legacy.record_run_event("independent_gap_fill_discarded", backend="firered", language=task_language)

    from twobyteasr.recognition.speaker_evidence import needs_moss_speakers
    from twobyteasr.recognition.speaker_strategy import resolve
    speaker_mode = resolve(runtime_context.asr_settings_snapshot or legacy.RUNTIME_SETTINGS)
    runtime_context.speaker_source = speaker_mode
    if speaker_mode!='moss':
        moss_payload['host_speakers']=[]
        if not moss_payload.get('references'):moss_payload['references']=copy.deepcopy(moss_payload.get('segments',[]))
    speaker_processing = {"mode":speaker_mode, "status":"single" if speaker_mode=='single' else 'provider',
                          'moss_called':primary_backend=='moss'}
    from twobyteasr.recognition.speaker_evidence import label_summary
    speaker_processing.update(enabled=speaker_mode != 'single', selected_backend=speaker_mode,
        primary_backend=primary_backend, job_id=runtime_context.job_id,
        preserve_detected_tracks=primary_backend == 'haas_ja' and speaker_mode == 'ecapa',
        stages={'primary': label_summary(moss_payload.get('segments', []))})
    if speaker_mode == 'moss' and primary_backend == 'moss':
        speaker_processing.update(status='completed', backend='moss')
        speaker_processing['stages'].update(moss_payload.get('metadata', {}).get('speaker_stages', {}))
    # Native output is reused exactly once. A recognizer without speaker
    # capability simply yields one lane; no extra model runs or native-label
    # requirement is inferred from retired recognition-stage switches.
    if primary_backend != 'moss':
        speaker_processing.update(status='single' if speaker_mode == 'single' else 'native', moss_called=False,
            text_transcription_repeated=False)
        from twobyteasr.providers.qwen31_asr import FLASH
        if speaker_mode == 'ecapa' or (primary_backend == 'api' and endpoint.get('model') == FLASH
                                     and guard_policy['strict'] and speaker_mode == 'native'):
            from twobyteasr.recognition.speaker_diarization import diarize
            speaker_processing.update(backend='ecapa', status='failed')
            try:
                worker = Path(legacy.SCRIPT_DIR) / 'workers' / 'speaker_embed_worker.py'
                if not worker.is_file():
                    worker = Path(legacy.SCRIPT_DIR) / 'speaker_embed_worker.py'
                separated, evidence = diarize(moss_payload['segments'], shared_audio, speech_regions,
                    sample_rate=legacy.AUDIO_SAMPLE_RATE, model_dir=paths['speaker_embedding'],
                    cache_dir=cache_context['cache_dir'], worker_path=worker, python=paths['main_python'])
                moss_payload.update(segments=separated, references=separated)
                speaker_processing.update(status='completed', cache_hit=evidence['cache_hit'],
                                          elapsed_seconds=evidence['elapsed_seconds'],
                                          stages={'independent_diarization': label_summary(separated)})
            except CancelledError:
                raise
            except Exception as exc:
                from twobyteasr.providers.provider_diagnostics import redact_diagnostics
                speaker_processing.update(failure_category=type(exc).__name__,
                                          failure_reason=redact_diagnostics(str(exc))[:300])
                legacy.add_review_item(0., '说话人需要确认', '獨立說話人分離失敗，已保留原辨識字幕。', priority=2)
        legacy.record_run_event('speaker_source', text_source=primary_backend,
            processing=speaker_processing)

    # Capture before host filtering, duplicate cleanup or voiceprint relabeling.
    # This is project evidence, independent of Stage 9 cache identities.
    from twobyteasr.recognition.speaker_recovery import candidate_snapshot, confirmation_message
    runtime_context.speaker_recovery = candidate_snapshot(
        moss_payload.get("segments", []), (), runtime_context.expected_speakers, source=speaker_mode,
    ) if moss_payload.get("segments") else {}
    runtime_context.speaker_recovery['processing'] = speaker_processing
    if speaker_processing.get('status') == 'failed':
        runtime_context.speaker_recovery['needs_confirmation'] = True
    if not moss_payload.get("segments"):
        raise RuntimeError(f"{primary_backend} 主力转写没有生成可用片段。")

    if mai_stream and long_pipeline is not None and (task_language!='zh' or speaker_mode not in ('native','single')
            or firered_early is None):
        long_pipeline.close()
        long_pipeline = runtime_context.long_pipeline = None
    if mai_stream and long_pipeline is not None:
        from twobyteasr.recognition.streaming_recognition import recording_slices, _digest
        accepted = moss_payload['segments']
        long_pipeline.recording_language = task_language
        if not long_pipeline.vad_ready.is_set():
            long_pipeline.set_vad(speech_regions)
        if getattr(long_pipeline,'recording_identity',None) != _digest(recording_slices(accepted)):
            long_pipeline.reconcile_recording(accepted)
        if not long_pipeline.timeline_done:
            long_pipeline.finish_timeline(firered_early)
    if long_pipeline is not None:
        from contextlib import ExitStack
        from types import SimpleNamespace
        with ExitStack() as vp_stack:
            vp_future = None
            if mai_stream and speaker_mode != 'single' and shared_audio is not None and moss_payload.get('segments'):
                vp_rows = [
                    SimpleNamespace(
                        start=float(r.get('start', 0.0)),
                        end=float(r.get('end', 0.0)),
                        speaker=str(r.get('speaker') or 'S00'),
                        confidence=r.get('confidence'),
                        words=list(r.get('words') or ()),
                    )
                    for r in moss_payload['segments']
                    if float(r.get('end', 0.0)) > float(r.get('start', 0.0))
                ]
                if vp_rows:
                    vp_future = start_scoped_voiceprint_review(
                        vp_stack, vp_rows, shared_audio, legacy, runtime_context, paths
                    )
            cues, segments = long_pipeline.collect()
            if legacy.FIRERED_ASR_BACKEND == 'local' and long_pipeline.timeline_final:
                from twobyteasr.recognition.independent_review import firered_source_run
                runtime_context.independent_asr_runs.append(firered_source_run(
                    long_pipeline.timeline_final, job_id=runtime_context.job_id, language=runtime_context.task_language,
                    coverage=(0, round(audio_seconds * 1000)),
                    input_identity=dict(runtime_context.media_identity, stream=dict(audio_stream or {}))))
            from twobyteasr.subtitle_rules.display_timing import protect_runtime_display_tails
            overlap_audit = protect_runtime_display_tails(cues, segments)
            legacy.relock_display_timing(cues, audio_seconds, timeline_fps, stage='ready_shards_collection', bridge=False)
            from twobyteasr.recognition import last_good_result
            from twobyteasr.subtitle_rules.sentence_heads import name_heard_lines
            name_heard_lines(cues)
            # All of it is recognized and paid for here: a failed check keeps the lines and lists them.
            cues = last_good_result.finalized(
                lambda: legacy.validate_final_cues(cues, segments, audio_seconds, validate_text=False),
                cues, segments, legacy, audio_seconds=audio_seconds, fps=timeline_fps)
            if speaker_mode != 'single':
                review_scoped_voiceprints(cues, shared_audio, legacy, runtime_context, paths, speaker_processing, audit_branch,
                                          future=vp_future, source_rows=segments)
        save_speaker_evidence(speaker_audit_root, 'final', legacy.serialize_cues(cues))
        speaker_processing['stages']['final_cues'] = label_summary(cues)
        legacy.record_run_event('speaker_identity_stages', **speaker_processing)
        legacy.record_run_event('display_overlap_classification', pairs=overlap_audit)
        from twobyteasr.recognition.timing_ledger import TimingLedger
        ledger = TimingLedger()
        ledger.checkpoint('ready_shards_collection', cues, reason='validated local timing; one final boundary check')
        ledger.acoustic(cues)
        saved = ledger.save(timing_evidence_root, job_id=runtime_context.job_id,
            language=runtime_context.task_language, timeline=str(legacy.FIRERED_ASR_BACKEND))
        legacy.record_run_event('timing_ledger', evidence=saved or '', stages=['ready_shards_collection'],
            shard_receipts=str(long_pipeline.root))
        for index in range(4, stage_total):
            legacy.record_run_event('stage_completed', index=index, total=stage_total,
                label='分片并行任务已完成', elapsed_seconds=0., parallel_summary=True,
                phase_details='long_pipeline_completed')
        model_statuses = _model_stage_summary(legacy)
        long_pipeline.close()
        runtime_context.long_pipeline = None
        return complete_media_run(cues=cues, segments=segments, file_index=file_index, file_total=file_total,
            started=started, audio_seconds=audio_seconds, txt_path=txt_path, srt_path=srt_path,
            stage_index=stage_total, stage_total=stage_total, legacy=legacy, runtime_context=runtime_context,
            include_srt=str(legacy.FIRERED_ASR_BACKEND) != 'off', model_statuses=model_statuses,
            cache_owners={'firered_primary': primary_backend.upper(), 'final_timing': str(legacy.FIRERED_ASR_BACKEND)})

    from twobyteasr.recognition.model_execution import review_model_id, text_review_status
    review_backend = str(legacy.QWEN_ASR_BACKEND)
    review_model = (review_model_id(review_backend) if review_backend != "api" else
                    "asr-api:" + str(getattr(legacy, "QWEN_ASR_API_MODEL", "") or "unrecorded"))
    equivalent_primary = "local" if primary_backend == "qwen_local" else primary_backend
    same_review_as_primary = review_backend == equivalent_primary

    def run_qwen_stage():
        audit_branch("qwen_review")
        if analysis_transcript:
            return _run_audited_model_stage(
                legacy,
                model_id=review_model,
                role="text_verification",
                backend="off",
                media_path=media_path,
                worker="",
                runtime="",
                runner=lambda: [],
                selected=False,
                skip_reason="analysis_transcript",
            )
        if same_review_as_primary:
            print("   [复用] 文字复核模型与主力模型相同，不重复加载。")
            return _run_audited_model_stage(
                legacy,
                model_id=review_model,
                role="text_verification",
                backend=review_backend,
                media_path=media_path,
                worker="",
                runtime="",
                runner=lambda: [],
                selected=False,
                skip_reason="same_as_primary",
            )
        resource = (
            "网络 API"
            if review_backend == "api"
            else (
                "GPU/CPU"
                if review_backend in {"whisper_turbo", "sensevoice", "funasr_nano", "haas_ja", "cohere_transcribe", "cohere_transcribe_nano"}
                else "GPU"
            )
        )
        if review_backend == "api":
            # 三十五轮：api 复核不再顶着 "Qwen3-ASR 局部复核" 的名字——
            # 用户看到 Qwen 字样会以为没切换服务商（用户实录）。
            try:
                from twobyteasr.providers.llm_config import (
                    asr_api_display,
                    qwen_asr_endpoint_from_settings,
                )

                api_label = asr_api_display(
                    qwen_asr_endpoint_from_settings(
                        getattr(legacy, "RUNTIME_SETTINGS", {}) or {}
                    )
                )
            except Exception:
                api_label = "ASR API"
            stage_label = f"在线 ASR API 文字复核（{api_label}）"
        else:
            stage_label = (
                "Whisper large-v3-turbo 文字复核"
                if review_backend == "whisper_turbo"
                else "Cohere Transcribe 2 Nano 文字复核" if review_backend == "cohere_transcribe_nano"
                else "Cohere Transcribe 2 文字复核" if review_backend == "cohere_transcribe"
                else (
                    f"{review_backend} 本地文字复核"
                    if review_backend in {"sensevoice", "funasr_nano", "firered", "firered_llm", "haas_ja"}
                    else "Qwen3-ASR VAD短块复核"
                )
            )
        def run_review():
            if review_backend == "firered_llm":
                return legacy.transcribe_firered_llm_reference(media_path, speech_regions, shared_audio, keep_empty=True)
            if review_backend == "firered":
                return with_task_pcm(shared_audio,legacy.transcribe_primary_reference,"firered",media_path,speech_regions,shared_audio,audio_seconds)
            if review_backend != "local":
                return legacy.transcribe_qwen_reference(media_path, speech_regions, shared_audio)
            glossary = getattr(runtime_context, "glossary_snapshot", None)
            return legacy.run_cached_stage("qwen", cache_context,
                lambda: with_task_pcm(shared_audio,legacy.transcribe_qwen_reference,media_path,speech_regions,shared_audio),
                should_cache=bool, extra_signature={
                    "language": runtime_context.task_language, "speech_regions": speech_regions,
                    "model": _path_signature(legacy.resolve_qwen_asr_local_source()),
                    "worker": _path_signature(paths["qwen_worker"]),
                    "glossary": glossary.digest if glossary else "",
                })
        return _run_audited_model_stage(
            legacy,
            model_id=review_model,
            role="text_verification",
            backend=review_backend,
            media_path=media_path,
            worker=(
                paths["qwen_worker"] if review_backend == "local" else
                paths["firered_worker"] if review_backend == "firered" else
                paths["firered_llm_worker"] if review_backend == "firered_llm" else ""
            ),
            runtime=(
                paths["main_python"] if review_backend in {"local", "firered"} else
                paths["firered_llm_python"] if review_backend == "firered_llm" else ""
            ),
            runner=lambda: legacy.run_timed_stage(
                6,
                stage_total,
                stage_label,
                resource,
                run_review,
            ),
            selected=True,
            allow_failure=True,
            preserve_empty=review_backend == "firered_llm",
            # 2026-10-14: the condition belongs outside the lambda. Inside it,
            # every non-local review (API, Whisper, SenseVoice, Fun-ASR Nano,
            # FireRed LLM) got a probe that returned None and was skipped as
            # "probe_failed" — the review stage never ran (user approved the fix).
            environment_probe=(
                (lambda: legacy.probe_qwen_environment(
                    paths["main_python"], str(legacy.resolve_qwen_asr_local_source())
                ))
                if review_backend == "local" else None
            ),
        )

    from twobyteasr.system.hardware import selected_cuda_components
    if primary_backend == "moss" or selected_cuda_components(legacy.RUNTIME_SETTINGS):
        gpu_snapshot = _gpu_runtime_snapshot()
    else:
        # No selected stage uses the GPU: skip the torch child process and
        # nvidia-smi (cloud-only and CPU plans, 2026-10-13).
        gpu_snapshot = {"status": "NOT_PROBED", "reason": "no_local_cuda_component",
                        "total_vram_gb": None, "free_vram_gb": None}
    gpu_status = str(gpu_snapshot.get("status") or "UNKNOWN")
    total_vram_gb = gpu_snapshot.get("total_vram_gb")
    free_vram_gb = gpu_snapshot.get("free_vram_gb")
    legacy.record_run_event("GPU_STATUS", **gpu_snapshot)
    min_vram_gb = legacy.PARALLEL_GPU_ASR_MIN_VRAM_GB
    parallel_gpu_asr = bool(
        not analysis_transcript
        and legacy.PARALLEL_GPU_ASR
        and primary_backend == "moss"
        and legacy.USE_FIRERED_BOUNDARY_REFINEMENT
        and legacy.FIRERED_ASR_BACKEND == "local"
        and legacy.USE_QWEN_ASR_REFERENCE
        and legacy.QWEN_ASR_BACKEND == "local"
        and gpu_status == "READY"
        and total_vram_gb is not None
        and free_vram_gb is not None
        and total_vram_gb >= min_vram_gb
        and free_vram_gb >= min_vram_gb
    )
    # Stability-first policy for dual heavy local GPU ASR:
    # FireRedASR2-AED + Qwen3-ASR-1.7B both do full model materialization + CUDA init.
    # Concurrent from_pretrained (or equivalent) + device_map / internal meta paths
    # have produced "Cannot copy out of meta tensor" and 15s wasted fallback on RTX 50-series.
    # We keep the parallel orchestration code, but for the known-risky local+local combo we run serially.
    # Inference overlap can be re-enabled later once loader is proven safe under concurrent load.
    if parallel_gpu_asr:
        both_local_gpu = (legacy.FIRERED_ASR_BACKEND == "local") and (legacy.QWEN_ASR_BACKEND == "local")
        if both_local_gpu:
            print("   [稳定优先] FireRed 与 Qwen3 同为本地 GPU 重模型，串行加载以避免 meta/并发初始化失败。")
            legacy.record_run_event("gpu_asr_parallel_skipped_local_dual", reason="both_local_gpu")
            parallel_gpu_asr = False
    if parallel_gpu_asr:
        print(
            f"   [并行加速] FireRed-AED 与 Qwen3-ASR 同时运行"
            f"（总显存 {total_vram_gb:.1f} GB / 空闲 {free_vram_gb:.1f} GB）。"
        )
        legacy.record_run_event(
            "gpu_asr_parallel",
            total_vram_gb=round(float(total_vram_gb), 2),
            free_vram_gb=round(float(free_vram_gb), 2),
            min_vram_gb=round(min_vram_gb, 2),
        )
        parallel_results = run_parallel_stages(
            legacy,
            {"firered": run_firered_stage, "qwen": run_qwen_stage},
            thread_name_prefix="gpu-asr",
            cancel_poll=_parallel_cancel_poll,
        )
        firered_result = parallel_results["firered"]
        qwen_chunks = parallel_results["qwen"]
        # Both recognizers deliberately return [] on CUDA/OOM failure. Retry only
        # the failed side after its sibling has released VRAM, preserving correctness.
        if not firered_result:
            print("   [显存回退] FireRed 并行结果为空，释放另一模型后串行重试。")
            legacy.record_run_event("gpu_asr_parallel_fallback", stage="firered")
            firered_result = run_firered_stage()
        if not qwen_chunks:
            print("   [显存回退] Qwen3 并行结果为空，释放另一模型后串行重试。")
            legacy.record_run_event("gpu_asr_parallel_fallback", stage="qwen")
            qwen_chunks = run_qwen_stage()
    else:
        if legacy.PARALLEL_GPU_ASR:
            legacy.record_run_event(
                "gpu_asr_parallel_skipped",
                total_vram_gb=(round(float(total_vram_gb), 2) if total_vram_gb is not None else None),
                free_vram_gb=(round(float(free_vram_gb), 2) if free_vram_gb is not None else None),
                gpu_status=gpu_status,
                min_vram_gb=round(min_vram_gb, 2),
            )
        firered_result = firered_early if firered_early or (gap_requested and firered_early is not None) else run_firered_stage()
        qwen_chunks = None

    # Stage 4 remains canonical for audit/count/cache provenance.  Stage 5
    # receives a single explicitly flattened token sequence at this boundary.
    firered_tokens = _flatten_firered_stage5_result(firered_result)
    legacy.record_run_event(
        "FIRERED_STAGE5_SCHEMA",
        producer="firered_adapter",
        consumer="build_moss_host_primary_segments",
        canonical_shape=schema_shape(firered_result),
        flat_shape=schema_shape(firered_tokens),
        canonical_segment_count=(len(firered_result.get("segments", [])) if isinstance(firered_result, dict) else 0),
        flat_segment_count=len(firered_tokens),
    )

    from twobyteasr.recognition.model_execution import timeline_model_id
    axis_model = timeline_model_id(getattr(legacy, 'FIRERED_ASR_BACKEND', 'local'), _model_stage_summary(legacy))
    axis_label = {'firered': 'FireRed', 'paraformer': 'Paraformer', 'whisper-turbo': 'Whisper-turbo',
                  'qwen_aligner': 'Qwen3-ForcedAligner'}.get(axis_model, axis_model)
    firered_selected = str(getattr(legacy, "FIRERED_ASR_BACKEND", "local")) not in {"off", "haas_native"}
    gap_checked=isinstance(firered_result,dict) and firered_result.get('metadata',{}).get('review_scope')=='gap_only'
    no_speech=isinstance(firered_result,dict) and firered_result.get('metadata',{}).get('no_speech_windows')
    firered_failed = bool(firered_selected and not firered_tokens and not gap_checked and not no_speech)
    if firered_failed:
        legacy.add_review_item(
            0.0,
            "时间轴模型 FireRed 未完成" if axis_model == 'firered' else "时间轴模型失败",
            f"时间轴模型 {axis_label} 未完成，保留 {primary_backend.upper()} 主稿及现有时间范围。",
            priority=3,
            severity="warning",
            model_id=axis_model,
        )
        legacy.record_run_event(
            "model_degraded",
            model_id=axis_model,
            role="timeline_alignment",
            fallback_owner=primary_backend,
            reason="no_firered_timeline_output" if axis_model == 'firered' else "no_timeline_output",
        )
    qwen_selected = bool(not analysis_transcript and legacy.USE_QWEN_ASR_REFERENCE
                         and not (legacy.QWEN_ASR_BACKEND in {'haas_ja', 'cohere_transcribe', 'cohere_transcribe_nano'}
                                  and task_language != 'ja'))
    # qwen_chunks is populated after the optional serial stage below.  The
    # selected/failed state is finalized there once every execution path has
    # had a chance to run.

    alternate_coverage_signature = alternate_dialogue_coverage_signature(
        primary_backend, speaker_mode, runtime_context, legacy,
    )
    primary_dependency = {
        'speaker_strategy':speaker_mode,
        'speaker_policy': 'primary-native-identities-v5' if primary_backend == 'api' else 'primary-native-identities-v4',
        'firered_review_scope': review_plan.mode if review_plan else 'full',
        "asr_result_schema_version": ASR_RESULT_SCHEMA_VERSION,
        "stage5_input_schema": "ASRResult+moss-flat-firered-flat-v3-owned-clocks",
        "backend": primary_backend,
        "primary": moss_payload["segments"],
        "vad": speech_regions,
        "timeline": firered_tokens,
        "firered_execution": _model_stage_summary(legacy).get("firered", {}),
        "upstream_artifact_hashes": {
            "moss": legacy.stable_digest(moss_payload),
            "firered": legacy.stable_digest(firered_tokens),
        },
        "model_identity": _path_signature(paths.get("firered_worker", "")),
        "runtime_version": str(paths.get("main_python", "")),
    }
    primary_dependency.update(alternate_coverage_signature)
    stage_index = 5
    audit_branch("alignment")
    if primary_backend == "moss":
        audit_branch("voiceprint")
    elif speaker_mode != 'single':
        legacy.record_run_event('recognition_branch_deferred', branch='voiceprint',
            reason='sample aligned speech before cloud text stages; validate groups against final cues')
    else:
        legacy.record_run_event("recognition_branch_skipped", branch="voiceprint",
            reason="single speaker strategy selected")
    segments = legacy.run_timed_stage(
        stage_index,
        stage_total,
        "筛选 MOSS 主播并建立主稿" if primary_backend == "moss" else "建立统一主稿",
        "CPU",
        lambda: legacy.run_cached_stage(
            "firered_primary",
            cache_context,
            lambda: (
                build_moss_host_primary_segments(
                    moss_payload,
                    firered_tokens,
                    speech_regions,
                    audio_seconds,
                    legacy,
                    shared_audio=shared_audio,
                    runtime_context=runtime_context,
                )
                if primary_backend == "moss" and speaker_mode=='moss'
                else build_alternate_primary_segments(
                    moss_payload.get("references", []),
                    firered_tokens,
                    legacy,
                    primary_backend,
                )
            ),
            encoder=legacy.serialize_segments,
            decoder=legacy.deserialize_segments,
            should_cache=lambda value: bool(value) and not firered_failed,
            extra_signature=primary_dependency,
        ),
    )

    if not (primary_backend == "moss" and speaker_mode == "moss"):
        coverage_checkpoint(runtime_context.speech_coverage, "alignment", segments)
        segments = apply_alternate_dialogue_coverage(
            segments, moss_payload.get("references", []), firered_tokens,
            speech_regions, audio_seconds, legacy, primary_backend,
            runtime_context=runtime_context,
        )

    filter_receipt = runtime_context.speaker_recovery.get('coverage_filter') or {}
    intentional = [(r['start'], r['end']) for r in filter_receipt.get('decisions', [])
                   if not r['retained'] and r.get('reason') == 'outside_selected_candidates']
    runtime_context.speech_coverage.setdefault('excluded_ranges', []).extend([list(r) for r in intentional])
    coverage_checkpoint(runtime_context.speech_coverage, 'speaker_filter', segments, excluded=intentional)
    save_speaker_evidence(speaker_audit_root, 'primary-before-placeholder-normalization', legacy.serialize_segments(segments))
    from twobyteasr.subtitle_rules.cue_cleanup import prepare_effective_sources
    segments = prepare_effective_sources(segments, speech_regions=speech_regions)
    speaker_processing['stages']['primary_segments'] = label_summary(segments)
    if primary_backend == 'moss':
        speaker_processing['stages'].update(moss_payload.get('metadata', {}).get('speaker_stages', {}))
    acoustic_already_used = False
    if analysis_transcript:
        qwen_chunks = []
        legacy.record_run_event('stage_skipped', index=6, total=stage_total,
            label='独立文字复核', resource='未启用', reason='analysis_transcript')
    elif qwen_chunks is None and legacy.USE_QWEN_ASR_REFERENCE:
        acoustic_already_used = (legacy.QWEN_ASR_BACKEND == 'firered' and (bool(firered_tokens) or gap_checked)
            and (_model_stage_summary(legacy).get('firered', {}).get('role') == 'independent_text_and_timing' or gap_checked))
        if acoustic_already_used:
            legacy.record_run_event('stage_skipped', index=6, total=stage_total,
                label='FireRedASR2-AED 独立文字复核', reason='same_execution_already_used_for_timeline')
            qwen_chunks = []
        else:
            qwen_chunks = run_qwen_stage()
    elif qwen_chunks is None:
        # 开关关闭时不执行 Qwen 阶段（含旧缓存命中），避免复用旧复核证据。
        qwen_chunks = []
        legacy.record_run_event('stage_skipped', index=6, total=stage_total,
            label='独立文字复核', resource='未启用', reason='review_backend_off')
    stage_index = 6
    from twobyteasr.recognition.independent_review import reading_run
    from twobyteasr.recognition.independent_review import firered_source_run
    model_receipts = _model_stage_summary(legacy)
    audio_identity = dict(runtime_context.media_identity)
    audio_identity['stream'] = dict(audio_stream or {})
    run_language = runtime_context.task_language
    coverage = (0, round(audio_seconds * 1000))
    primary_model = (('asr-api:' + str(getattr(legacy, 'QWEN_ASR_API_MODEL', '') or 'unrecorded'))
                     if primary_backend == 'api' else primary_backend)
    # Supplementary AED and API windows are not another native primary vote.
    from twobyteasr.recognition.speech_coverage import recovery_speaker, FILL_ROW_SOURCE
    primary_readings = [r for r in moss_payload['segments'] if not (r.get('source') == FILL_ROW_SOURCE
                        or r.get('recovered_speaker') or recovery_speaker(r.get('speaker')))]
    runtime_context.independent_asr_runs.append(reading_run(primary_model, primary_backend,
        'primary_transcription', primary_readings, job_id=runtime_context.job_id,
        language=run_language, coverage=coverage, input_identity=audio_identity))
    review_receipt = model_receipts.get(review_model, {})
    if review_receipt.get('role') != 'text_verification':
        review_receipt = {}
    review_skip = ("same_as_primary" if same_review_as_primary else
                   "same_execution_already_used_for_timeline" if acoustic_already_used else "")
    review_status, review_reason = text_review_status(
        selected=qwen_selected, skipped_reason=review_skip,
        has_text=any(str(chunk.get('text') or '').strip() for chunk in qwen_chunks),
        receipt=review_receipt)
    if review_status in {'completed', 'empty', 'failed'}:
        review_run = reading_run(review_model, review_backend, 'text_verification',
            qwen_chunks, job_id=runtime_context.job_id, language=run_language, coverage=coverage,
            status=review_status, reason=review_reason, input_identity=audio_identity)
        # reading_run also rejects candidates with unusable timing.
        review_status = review_run['status']
        if review_status == 'empty' and not review_run['reason']:
            review_run['reason'] = 'empty_result'
        runtime_context.independent_asr_runs.append(review_run)
    firered_receipt = model_receipts.get('firered', {})
    if (firered_receipt.get('role') == 'independent_text_and_timing' and primary_backend != 'firered'
            and legacy.FIRERED_ASR_BACKEND == 'local'):
        runtime_context.independent_asr_runs.append(firered_source_run(
            firered_result,
            job_id=runtime_context.job_id, language=run_language, coverage=coverage,
            status='failed' if firered_receipt.get('failed') and firered_receipt.get('failure_reason') != 'empty_result' else 'completed',
            reason=firered_receipt.get('failure_reason', ''), input_identity=audio_identity))
    for run in runtime_context.independent_asr_runs:
        legacy.record_run_event('independent_asr_receipt', **{key: run[key] for key in
            ('execution_id', 'model_id', 'backend', 'role', 'result_type', 'status', 'reason', 'coverage_ms')},
            candidate_count=sum(row['status'] == 'decoded' for row in run['windows']))
    pre_review_text = {str(segment.segment_id): segment.text for segment in segments}
    segments = attach_qwen_review_evidence(segments, qwen_chunks, legacy)
    if getattr(runtime_context, "task_language", "") == "ja" and not moss_payload.get("host_speakers"):
        # build_moss_host_primary_segments records the hosts on a validated
        # copy, so this payload never carried them and the Qwen-supported
        # restoration below silently did nothing. Japanese tasks (no FireRed
        # evidence at all) restore other characters from the Qwen review.
        selected = (((moss_payload.get("metadata") or {}).get("speaker_stages") or {})
                    .get("selected_hosts") or {}).get("labels")
        moss_payload["host_speakers"] = list(selected or sorted({segment.speaker for segment in segments}))
        legacy.record_run_event("host_speakers_propagated", hosts=moss_payload["host_speakers"],
                                reason="validated_copy_kept_host_speakers", language="ja")
    originals = segments if guard_policy['strict'] else None
    segments, _restored_dialogue_count = restore_qwen_supported_dialogue_segments(
        segments,
        qwen_chunks,
        moss_payload,
        firered_tokens,
        speech_regions,
        legacy,
        runtime_context=runtime_context,
    )
    add_qwen_skeleton_gap_review_items(
        segments,
        qwen_chunks,
        moss_payload,
        legacy,
    )
    before_fusion = _fusion_sources(
        segments, originals, primary_model=primary_model,
        axis_model=axis_model if not firered_failed else '',
        review_model=review_model if review_status == 'completed' else '')
    segments = reconcile_firered_moss_qwen(segments, legacy, timeline_tokens=firered_tokens)
    segments = protect_fusion(before_fusion, segments, guard_policy, legacy.record_run_event)
    qwen_failed = review_status in {"empty", "failed"}
    if qwen_failed:
        detail = ("没有返回可用候选" if review_status == "empty" else "未完成")
        legacy.add_review_item(
            0.0,
            "文字复核无可用候选" if review_status == "empty" else "文字复核模型未完成",
            f"独立文字复核（{review_model}）{detail}，当前保留 {primary_backend.upper()} 主稿及已获得的时间轴证据",
            priority=3,
            severity="warning",
            model_id=review_model,
        )
        legacy.record_run_event(
            "model_degraded",
            model_id=review_model,
            role="text_verification",
            backend=review_backend,
            status=review_status,
            fallback_owner=primary_model,
            reason="empty_result" if review_status == "empty" else "review_failed",
        )
    review_label = 'Qwen3' if review_backend == 'local' else review_backend
    from twobyteasr.recognition.word_ownership import acoustic_observations
    word_index = TimeWindowIndex(firered_tokens or ())
    for segment in segments:
        # Preserve each model's own evidence.  ``reference_consensus`` is a
        # lexical similarity score and must never overwrite FireRed timing or
        # Qwen confidence.
        segment.caption_arbitration = dict(segment.caption_arbitration or {})
        segment.caption_arbitration['acoustic_words'] = acoustic_observations(
            segment, word_index.candidates(segment.start, segment.end), axis_model)
        segment.moss_start = float(segment.moss_start or segment.start)
        segment.moss_end = float(segment.moss_end or segment.end)
        if segment.firered_text and segment.firered_end > segment.firered_start:
            segment.firered_start = float(segment.firered_start)
            segment.firered_end = float(segment.firered_end)
        else:
            segment.firered_start = 0.0
            segment.firered_end = 0.0
            segment.firered_alignment_confidence = 0.0
        segment.qwen_text = str(segment.qwen_asr_text or "")
        if not segment.qwen_text:
            segment.qwen_confidence = 0.0
        segment.final_text = str(segment.text or "")
        if primary_backend.startswith('vibevoice_'):
            segment.final_start=float(segment.start)
            segment.final_end=float(segment.end)
            segment.final_timing_owner='FireRed acoustic word alignment' if segment.words else 'VibeVoice chunk bounds (word alignment unavailable)'
        elif str(segment.final_timing_owner).endswith('timestamps'):
            segment.final_start=float(segment.start)
            segment.final_end=float(segment.end)
        elif segment.firered_text and segment.firered_end > segment.firered_start:
            segment.final_start = float(segment.firered_start)
            segment.final_end = max(
                segment.final_start + 0.01, float(segment.firered_end)
            )
            segment.final_timing_owner = axis_label
            if axis_model == 'whisper-turbo' or (axis_model == 'paraformer'
                                                  and not segment.caption_arbitration['acoustic_words']):
                segment.caption_arbitration['word_timing'] = {
                    'basis': 'uniform_display_estimate', 'source': 'distributed_timeline',
                    'timestamp_source': 'whisper-timeline' if axis_model == 'whisper-turbo' else 'paraformer-distributed'}
                segment.final_timing_owner += ' sentence bounds (estimated)'
        elif (segment.caption_arbitration.get('forced_alignment_window') or {}).get('end', 0) > (
                segment.caption_arbitration.get('forced_alignment_window') or {}).get('start', 0):
            window = segment.caption_arbitration['forced_alignment_window']
            segment.final_start = float(window['start'])
            segment.final_end = max(segment.final_start + 0.01, float(window['end']))
            segment.final_timing_owner = "Qwen3-ForcedAligner"
        else:
            segment.final_start = float(segment.start)
            segment.final_end = float(segment.end)
            segment.final_timing_owner = (
                f"{primary_backend.upper()} (degraded: {axis_label} unavailable)"
                if firered_failed
                else primary_backend.upper()
            )
        owners = [primary_backend.upper()]
        if segment.firered_text and axis_model in {'firered', 'paraformer', 'whisper-turbo'}:
            owners.append(axis_label)
        if segment.qwen_text and review_label not in {'off', ''}:
            owners.append(review_label)
        segment.final_text_owner = '+'.join(owners)
    fused_review_counts = _record_fused_review_classification(
        legacy,
        segments,
        firered_selected=firered_selected,
        firered_failed=firered_failed,
        qwen_selected=qwen_selected,
        qwen_failed=qwen_failed,
    )
    real_three_source_cues = _real_three_source_cue_evidence(segments, limit=5)
    legacy.record_run_event(
        "real_three_source_cues",
        cue_count=len(real_three_source_cues),
        cues=real_three_source_cues,
        evidence="MOSS+FireRed+Qwen real outputs",
    )
    if analysis_transcript:
        # Stage 6 is the first post-ASR local grouping stage in analysis mode;
        # expensive review stages are absent rather than shown as fake work.
        stage_index = 5

    save_speaker_evidence(speaker_audit_root, "aligned", legacy.serialize_segments(segments))
    voiceprint_future = None
    if primary_backend != 'moss' and speaker_mode != 'single' and shared_audio is not None:
        voiceprint_future = start_scoped_voiceprint_review(
            background, segments, shared_audio, legacy, runtime_context, paths,
            segment_review=mai_independent_cache and not speaker_processing.get("preserve_detected_tracks"))
    japanese_task = getattr(runtime_context, "task_language", "") == _JA
    english_task = getattr(runtime_context, "task_language", "") == "en"
    korean_task = getattr(runtime_context, "task_language", "") == "ko"
    from twobyteasr.subtitle_rules.language_rules import EUROPEAN as _EUROPEAN
    european_task = getattr(runtime_context, "task_language", "") in _EUROPEAN
    audio_reason = ('japanese_audio' if japanese_task else 'english_audio' if english_task else 'korean_audio'
                    if korean_task else f'{runtime_context.task_language}_audio')
    if (japanese_task or english_task or korean_task or european_task) and not analysis_transcript:
        # FireRedASR2-LLM is a Chinese recognizer: never a vote on Japanese, English or Korean text.
        stage_index += 1
        legacy.record_run_event('stage_skipped', index=stage_index, total=stage_total,
            label='FireRedASR2-LLM 争议片段复核', resource='未启用', reason=audio_reason)
    if not analysis_transcript and not japanese_task and not english_task and not korean_task and not european_task:
        stage_index += 1
        segments = legacy.run_timed_stage(
            stage_index,
            stage_total,
            "FireRedASR2-LLM 争议片段复核",
            "可选远程/高显存 GPU",
            lambda: legacy.run_cached_stage(
                "firered_llm",
                cache_context,
                lambda: safe_review_disputes_with_firered_llm(segments, shared_audio, legacy),
                encoder=legacy.serialize_segments,
                decoder=legacy.deserialize_segments,
                should_cache=lambda rows: any(segment.firered_llm_text for segment in rows),
                extra_signature={
                    "segments": legacy.serialize_segments(segments),
                    "endpoint": os.environ.get("FIRERED_LLM_ENDPOINT", ""),
                    "model": _path_signature(paths["firered_llm"]),
                    "worker": _path_signature(paths["firered_llm_worker"]),
                    "min_gpu_gb": FIRERED_LLM_MIN_GPU_GB,
                },
            ),
        )

    from twobyteasr.glossary.terminology import runtime_snapshot
    from twobyteasr.glossary.source_review_policy import VERSION as REVIEW_POLICY, preserve_source_for_delivery
    term_snapshot = runtime_snapshot(legacy)
    # The frozen snapshot is now language-scoped. Foreign source passes see
    # only explicitly labelled names, never the old und/Chinese alias table.
    from twobyteasr.glossary.multilingual_terms import apply_source_terms
    import copy as _review_copy
    # 冰狐宝, 冰虎宝, 冰狐堡: one name, one spelling, before anything reads the text.
    from twobyteasr.subtitle_rules.one_spelling import unify_segments
    segments = unify_segments(segments, term_snapshot, language=getattr(runtime_context, 'task_language', ''),
                              record=legacy.record_run_event)
    source_segments = segments
    segments = _review_copy.deepcopy(segments)
    segments = apply_source_terms(segments, legacy, snapshot=term_snapshot)
    validate_edits(snapshot_text(source_segments, guard_policy), segments, guard_policy, 'source_glossary', legacy.record_run_event)

    if text_plan.polish:
        before_polish = snapshot_text(segments, guard_policy)
        stage_index += 1
        from twobyteasr.providers.asr_provider_snapshot import task_provider_snapshot
        polish_snapshot = task_provider_snapshot('polish')
        legacy.record_run_event("asr_provider_snapshot", job_id=runtime_context.job_id,
                                stage="polished", **polish_snapshot.public_identity())
        segments = legacy.run_timed_stage(
            stage_index,
            stage_total,
            "云端模型受限校对",
            f"{polish_snapshot.provider}/{polish_snapshot.model} · {polish_snapshot.transport}+本地安全裁决",
            lambda: legacy.run_cached_stage(
                "polished",
                cache_context,
                lambda: legacy.polish_subtitles(segments, base_name, cache_context),
                encoder=legacy.serialize_segments,
                decoder=legacy.deserialize_segments,
                extra_signature={'review_policy': REVIEW_POLICY, 'segments': legacy.serialize_segments(segments)},
            ),
        )
        validate_edits(before_polish, segments, guard_policy, 'ai_proofread', legacy.record_run_event)
    post_polish_started = time.perf_counter()
    # Search owns an independent scope/cache and runs even after a text hit.
    from twobyteasr.glossary.domain_terms import run_optional_term_verification
    before_term_verification = snapshot_text(segments, guard_policy)
    segments = run_optional_term_verification(segments, base_name, cache_context)
    validate_edits(before_term_verification, segments, guard_policy, 'domain_terms', legacy.record_run_event)
    verified_at = time.perf_counter()
    # 即使命中旧缓存，仍在本地执行术语与成片规则；后续全文断句会依据
    # 规整后的文字和说话人插话边界重新计算缓存签名。
    save_speaker_evidence(speaker_audit_root, 'corrected-before-editorial', legacy.serialize_segments(segments))
    before_editorial = snapshot_text(segments, guard_policy)
    segments = legacy.apply_editorial_segment_rules(segments, preserve_source_ids=True)
    validate_edits(before_editorial, segments, guard_policy, 'editorial', legacy.record_run_event)
    # Cloud/cached polishing and editorial formatting may alter casing. The
    # authoritative local pass runs before grouping and its word alignment.
    before_final_glossary = snapshot_text(segments, guard_policy)
    segments = apply_source_terms(segments, legacy, snapshot=term_snapshot)
    validate_edits(before_final_glossary, segments, guard_policy, 'source_glossary_final', legacy.record_run_event)
    segments = preserve_source_for_delivery(source_segments, segments, record=legacy.record_run_event,
        summary=runtime_context.polishing_summary)
    from twobyteasr.recognition.source_duplicates import remove_exact_source_copies
    grouping_seed = segments
    segments = remove_exact_source_copies(segments, record=legacy.record_run_event, stage="adopted_draft")
    if segments is grouping_seed:
        grouping_seed = None
    from twobyteasr.recognition.edited_text_alignment import aligner_available, realign_edited_segments
    from twobyteasr.subtitle_rules.language_rules import qwen_language_name
    alignment_backend = str(getattr(legacy, "FIRERED_ASR_BACKEND", "off"))
    # No cold aligner load for a few edited lines (2026-12-07): see aligner_available.
    realign_edited_segments(segments, shared_audio, legacy, enabled=alignment_backend not in {"off", "haas_native"},
        language=qwen_language_name(getattr(runtime_context, "task_language", "zh")),
        evidence_dir=timing_evidence_root, previous_text=pre_review_text,
        aligner_loaded=aligner_available(alignment_backend, runtime_context))
    save_speaker_evidence(speaker_audit_root, "polished", legacy.serialize_segments(segments))
    legacy.record_run_event('grouping_preparation_timing', source_rows=len(segments),
        term_verification_seconds=verified_at-post_polish_started,
        editorial_and_evidence_seconds=time.perf_counter()-verified_at)
    if getattr(runtime_context, "task_language", "") == "ja":
        # Japanese line breaks follow bunsetsu boundaries of these exact texts
        # (nagisa in the main runtime, no model). Without it the script-class
        # heuristic protects words but cannot split long hiragana stretches.
        from twobyteasr.subtitle_rules import japanese_morphology
        japanese_morphology.prepare_task_document([segment.text for segment in segments],
                                                  legacy.record_run_event, scope="task")

    grouping_uses_ai = text_plan.group
    stage_index += 1
    if grouping_uses_ai:
        from twobyteasr.providers.asr_provider_snapshot import task_provider_snapshot
        runtime_context.provider_snapshot = task_provider_snapshot('group')
        legacy.record_run_event("asr_provider_snapshot", job_id=runtime_context.job_id,
                                stage="grouped", **runtime_context.provider_snapshot.public_identity())
    from twobyteasr.subtitle_rules.segmentation_profiles import current_profile,task_language_tag
    grouping_profile=current_profile()
    legacy.record_run_event('segmentation_language_policy',language=task_language_tag(),
        policy=grouping_profile.fingerprint,unit=grouping_profile.unit,
        hard_max=grouping_profile.hard_max,max_seconds=grouping_profile.max_seconds,strategy=grouping_profile.strategy)
    if grouping_uses_ai and grouping_profile.code == 'zh' and not primary_backend.startswith('vibevoice_'):
        # 2026-11-22 (user): natural pauses (space / ，) inside long sentences,
        # marked by the grouping model before line breaking.
        from twobyteasr.subtitle_rules.pause_marks import mark_pause_spaces, PROMPT_VERSION as PAUSE_PROMPT
        _unmarked = segments
        pause_token = runtime_context.cancellation_token
        pause_failures = []
        segments = legacy.run_cached_stage(
            'pause_marks', cache_context,
            lambda: mark_pause_spaces(_unmarked, runtime_context.provider_snapshot,
                                      record=legacy.record_run_event, failed=pause_failures,
                                      cancel_check=lambda: bool(pause_token and pause_token.is_cancelled)),
            encoder=legacy.serialize_segments, decoder=legacy.deserialize_segments,
            should_cache=lambda _rows: not pause_failures,
            extra_signature={'segments': legacy.serialize_segments(_unmarked), 'prompt': PAUSE_PROMPT,
                             'provider': runtime_context.provider_snapshot.fingerprint})
    # Once more: since the rows were prepared 五十三 and 五十四 became 53 and 54. Line breaking
    # keeps the two apart with a space, and its answer is checked against these rows.
    segments = prepare_effective_sources(segments, speech_regions=speech_regions)
    # Segmentation conserves the adopted post-proofread source. Its legal
    # spelling/terminology edits are traced separately from later text loss.
    coverage_checkpoint(runtime_context.speech_coverage,'prepared_source',segments)
    # 2026-12-12: from here on the transcript exists. A step that fails hands
    # over the previous step's result instead of ending the task without subtitles.
    from twobyteasr.recognition import last_good_result
    def grouped_stage(*args, **options):
        return last_good_result.grouped(lambda: legacy.run_cached_stage(*args, **options),
                                        segments, legacy, runtime_context, grouping_uses_ai, firered_tokens)
    if grouping_profile.strategy=='space':
        # 2026-10-14: English lines are cut between words by the English rules
        # (twobyteasr/subtitle_rules/english_segmentation.py); the AI only picks break positions.
        # 2026-10-19: Spanish/German/French/Portuguese/Italian/Russian use the same
        # breaker with their own word lists (european_text.LEXICONS).
        from twobyteasr.subtitle_rules import english_segmentation, european_text
        word_lexicon = european_text.lexicon(grouping_profile.code) if grouping_profile.code!='en' else None
        word_label = european_text.LABELS.get(grouping_profile.code,grouping_profile.name) if grouping_profile.code!='en' else "英文"
        cues = legacy.run_timed_stage(
            stage_index, stage_total,
            f"云端模型{word_label}断句" if grouping_uses_ai else f"本地规则{word_label}断句",
            "按单词断句：句末/逗号/连词优先，不在单词中间切" + ("（AI 只给断点）" if grouping_uses_ai else ""),
            lambda: grouped_stage(
                "grouped" if grouping_uses_ai else "grouped_local",
                cache_context,
                lambda: (english_segmentation.group_english_with_ai(
                    segments, firered_tokens, runtime_context.provider_snapshot, lexicon=word_lexicon, speech_regions=speech_regions)
                    if grouping_uses_ai
                    else english_segmentation.group_english(segments, firered_tokens, lexicon=word_lexicon)),
                encoder=legacy.serialize_cues,
                decoder=legacy.deserialize_cues,
                extra_signature={
                    **alternate_coverage_signature,
                    "segments": legacy.serialize_segments(segments),
                    "firered_tokens": firered_tokens,
                    "speech_regions": speech_regions,
                    "vad_execution": getattr(speech_regions, 'execution', {}),
                    "use_ai": grouping_uses_ai,
                    "english_rules": english_segmentation.grouping_prompt_version(word_lexicon),
                },
            ),
        )
    elif grouping_profile.strategy=='eojeol':
        # 2026-10-19: Korean lines are cut between words (어절) by the Korean rules
        # (twobyteasr/subtitle_rules/korean_segmentation.py); the AI only picks break positions.
        from twobyteasr.subtitle_rules import korean_segmentation
        cues = legacy.run_timed_stage(
            stage_index, stage_total,
            "云端模型韩语断句" if grouping_uses_ai else "本地规则韩语断句",
            "按词断句：句末/逗号/连接词尾优先，不在词中间切" + ("（AI 只给断点）" if grouping_uses_ai else ""),
            lambda: grouped_stage(
                "grouped" if grouping_uses_ai else "grouped_local",
                cache_context,
                lambda: (korean_segmentation.group_korean_with_ai(
                    segments, firered_tokens, runtime_context.provider_snapshot) if grouping_uses_ai
                    else korean_segmentation.group_korean(segments, firered_tokens)),
                encoder=legacy.serialize_cues,
                decoder=legacy.deserialize_cues,
                extra_signature={
                    **alternate_coverage_signature,
                    "segments": legacy.serialize_segments(segments),
                    "firered_tokens": firered_tokens,
                    "use_ai": grouping_uses_ai,
                    "korean_rules": korean_segmentation.grouping_prompt_version(),
                },
            ),
        )
    elif grouping_profile.strategy=='conservative':
        from twobyteasr.subtitle_rules.grouping import retain_source_utterances
        cues=legacy.run_timed_stage(stage_index,stage_total,'保守原句断句',
            '缺少可靠词边界时保留原句，不逐字符硬切',
            lambda: grouped_stage('grouped_local',cache_context,
                lambda: retain_source_utterances(segments,grouping_profile),
                encoder=legacy.serialize_cues,decoder=legacy.deserialize_cues,
                extra_signature={'segments':legacy.serialize_segments(segments),'language_policy':grouping_profile.fingerprint}))
    else:
        from twobyteasr.recognition.cue_forced_alignment import chinese_final_alignment
        can_resume_grouping = (grouping_profile.code in {'zh', 'ja'} and not analysis_transcript
            and not primary_backend.startswith('vibevoice_')
            and not chinese_final_alignment(runtime_context.task_language, legacy.FIRERED_ASR_BACKEND))
        if can_resume_grouping:
            grouping_checkpoint.save(runtime_context, legacy, segments, firered_tokens, speech_regions,
                seconds=audio_seconds, fps=timeline_fps, stage=stage_index, use_ai=grouping_uses_ai,
                cache_context=cache_context, grouping_seed=grouping_seed,
                delivery=dict(include_srt=alignment_backend != "off", model_statuses=_model_stage_summary(legacy),
                    local_alignment=japanese_task and alignment_backend not in {"off", "haas_native"},
                    review_classification=fused_review_counts, real_three_source_cues=real_three_source_cues))
        cues = legacy.run_timed_stage(
        stage_index,
        stage_total,
        "云端模型全文智能断句" if grouping_uses_ai else "本地规则全文断句",
        (
            f"{runtime_context.provider_snapshot.provider}/{runtime_context.provider_snapshot.model} · {runtime_context.provider_snapshot.transport}+说话人插话保护"
            if grouping_uses_ai
            else ("VibeVoice 原生块+真实词级对齐+块级待审" if primary_backend.startswith('vibevoice_')
                  else "MOSS 自然语句+日语文节+对齐停顿" if getattr(runtime_context, "task_language", "") == "ja"
                  else "MOSS 自然语句+FireRed 停顿+本地护栏")
        ),
        lambda: grouped_stage(
            "grouped" if grouping_uses_ai else "grouped_local",
            cache_context,
            lambda: (__import__('twobyteasr.recognition.optional_timing',fromlist=['grouping']).grouping(
                    segments,firered_tokens,legacy,speech_regions=speech_regions,
                    protect_all_source_boundaries=False,cache_context=cache_context,use_ai=grouping_uses_ai,
                    provider_snapshot=runtime_context.provider_snapshot)
                if primary_backend.startswith('vibevoice_') else legacy.group_subtitles(
                    segments,
                    firered_tokens=firered_tokens,
                    speech_regions=speech_regions,
                    protect_all_source_boundaries=False,
                    cache_context=cache_context,
                    use_ai=grouping_uses_ai,
                    provider_snapshot=runtime_context.provider_snapshot,
                    packing_segments=grouping_seed,
            )),
            encoder=legacy.serialize_cues,
            decoder=legacy.deserialize_cues,
            extra_signature={
                **alternate_coverage_signature,
                "segments": legacy.serialize_segments(segments),
                "firered_tokens": firered_tokens,
                "speech_regions": speech_regions,
                "use_ai": grouping_uses_ai,
                **_grouping_prompt_signature(grouping_uses_ai),
            },
        ),
    )

    if mai_independent_cache:
        from twobyteasr.recognition.mai_boundaries import repair_compressed
        last_good_result.optional(
            lambda: repair_compressed(cues, shared_audio, audio_seconds, legacy, runtime_context, segments=segments),
            cues, legacy, step='compressed_cue_repair')
    last_good_result.optional(lambda: audit_cues(
        cues, segments, guard_policy, 'ai_grouping' if grouping_uses_ai else 'local_grouping', legacy.record_run_event),
        cues, legacy, step='speaker_audit')
    last_good_result.optional(lambda: save_speaker_evidence(
        speaker_audit_root, 'grouped-before-final-timing', legacy.serialize_cues(cues)), None, legacy, step='speaker_evidence')
    # 2026-10-22 (MFA plan step 5): every step that moves caption times, in order (timing_ledger).
    from twobyteasr.recognition.timing_ledger import TimingLedger
    timing_ledger = TimingLedger()
    coverage_checkpoint(runtime_context.speech_coverage, 'segmentation', cues)
    timing_ledger.checkpoint("grouped", cues, reason="captions as line breaking cut them, before the display rules")
    stage_index += 1
    timing_owner, timing_owner_counts = _timing_owners(segments)
    cues = legacy.run_timed_stage(
        stage_index,
        stage_total,
        "锁定最终字幕时间轴",
        "CPU+帧量化",
        lambda: last_good_result.finalized(lambda: legacy.run_cached_stage(
            "final_timing",
            cache_context,
            lambda: finalize_cues(
                list(cues),
                segments,
                firered_tokens,
                speech_regions,
                audio_seconds,
                timeline_fps,
                legacy,
            ),
            encoder=legacy.serialize_cues,
            decoder=legacy.deserialize_cues,
            extra_signature={
                **alternate_coverage_signature,
                "cues": legacy.serialize_cues(cues),
                "mode": "vibevoice-native-chunk-measured-words-v1" if primary_backend.startswith('vibevoice_') else "measured-onset-same-speaker-hold120-v8",
                "firered_execution": _model_stage_summary(legacy).get("firered", {}),
                "firered_result_hash": legacy.stable_digest(firered_tokens),
                "final_timing_owner": timing_owner,
                "timing_owner_counts": timing_owner_counts,
                "upstream_artifact_hashes": {
                    "firered": legacy.stable_digest(firered_tokens),
                    "firered_primary": legacy.stable_digest(legacy.serialize_segments(segments)),
                },
                "model_identity": _path_signature(paths.get("firered_worker", "")),
                "runtime_version": str(paths.get("main_python", "")),
            },
        ), cues, segments, legacy, audio_seconds=audio_seconds, fps=timeline_fps),
    )

    # Run outside the cache callback too: old final_timing artifacts may carry
    # editorial tails across a different speaker's source onset.
    from twobyteasr.subtitle_rules.display_timing import protect_runtime_display_tails
    timing_ledger.checkpoint("final_timing", cues, reason="display rules: onsets, reading tails, frame grid, "
                             "short-gap bridging (a cached result keeps the earlier run's times)")
    overlap_audit = last_good_result.optional(lambda: protect_runtime_display_tails(cues, segments),
                                              cues, legacy, step='display_tails', default=[])
    timing_ledger.checkpoint("display_tails", cues, reason="reading tails kept off another speaker's onset",
                             receipts=overlap_audit)
    # 2026-10-22: Chinese too when its timeline is a forced aligner (MFA or Qwen3).
    from twobyteasr.recognition.cue_forced_alignment import chinese_final_alignment
    chinese_aligned = chinese_final_alignment(getattr(runtime_context, "task_language", ""),
                                              getattr(legacy, "FIRERED_ASR_BACKEND", "local"))
    if (japanese_task or english_task or korean_task or european_task or chinese_aligned) and not analysis_transcript and alignment_backend not in {"off", "haas_native"}:
        def refine_word_times():
            # Word timing must belong to the text the user will edit: align each
            # final caption's current text (adjacent same-speaker captions together).
            from twobyteasr.recognition.cue_forced_alignment import align_final_cues
            from twobyteasr.subtitle_rules.language_rules import qwen_language_name
            from twobyteasr.subtitle_rules.european_text import LABELS as _EU_LABELS
            timing_label = ('中文字级时间' if chinese_aligned else '英语单词时间' if english_task else '韩语字词时间' if korean_task
                            else f'{_EU_LABELS[runtime_context.task_language]}单词时间' if european_task else '日语字级时间')
            print(f"   [{timing_label}] 按最终字幕文字对齐（同说话人相邻字幕成段对齐）…")
            aligned_cues = align_final_cues(cues, shared_audio, legacy, speech_regions=speech_regions,
                                            language=qwen_language_name(runtime_context.task_language) or "Japanese",
                                            evidence_dir=timing_evidence_root)
            measured = sum(1 for cue in cues if any(
                piece.get("start_basis") == "model" and piece.get("end_basis") == "model"
                for piece in (getattr(cue, "forced_alignment", None) or {}).get("segments") or ()))
            print(f"   [{timing_label}] {measured}/{len(cues)} 条字幕有模型实测的字词片段"
                  + (f"；{len(cues) - measured} 条只有估算（边界不可靠或整段被压缩），工作台会标出。"
                     if measured < len(cues) else "。"))
            legacy.record_run_event("japanese_word_timing_summary", cues=len(cues), attached=aligned_cues,
                                    language=str(runtime_context.task_language or "ja"),
                                    measured=measured)
            timing_ledger.checkpoint("final_cue_alignment", cues, reason="word timing of the final text; times unchanged")
            # Cuts inside one speaker's utterance that the aligner did not measure
            # were estimated by line breaking; move them to the pause in the audio
            # when (and only when) there is a clear one.
            from twobyteasr.recognition.cue_boundary_refine import apply_to_runtime_cues
            snapped = apply_to_runtime_cues(cues, shared_audio, legacy, fps=timeline_fps)
            timing_ledger.checkpoint("pause_snap", cues, reason="unmeasured cuts moved to a clear pause", receipts=snapped)
            if snapped:
                print(f"   [{'中文切点' if chinese_aligned else '英语切点' if english_task else '日语切点'}] {len(snapped)} 个未实测的切点移到了前面的停顿处（中位 "
                      f"{sorted(c['old_ms'] - c['new_ms'] for c in snapped)[len(snapped) // 2]} ms）。")
            # Refined boundaries return to the frame grid before the delivery
            # pass closes short gaps against those final endpoints.
            legacy.relock_display_timing(cues, audio_seconds, timeline_fps, stage="after_word_refinements", bridge=False)
            timing_ledger.checkpoint("display_rules", cues, reason="frame grid and minimum duration after word refinements")
        last_good_result.optional(refine_word_times, cues, legacy, step='final_word_timing', category='字级对齐失败',
            detail='按最终文字重新量时间这一步没有完成，字幕沿用断句时的时间；可以在工作台重新对齐。')
    def save_ledger():
        timing_ledger.acoustic(cues)
        return timing_ledger.save(timing_evidence_root, job_id=str(getattr(runtime_context, "job_id", "") or ""),
                                  language=str(getattr(runtime_context, "task_language", "") or ""),
                                  timeline=str(getattr(legacy, "FIRERED_ASR_BACKEND", "") or ""))
    saved_ledger = last_good_result.optional(save_ledger, None, legacy, step='timing_ledger')
    legacy.record_run_event("timing_ledger", evidence=saved_ledger or "",
                            stages=[row["stage"] for row in timing_ledger.stages])
    # API speaker labels belong only to their request, and MOSS Pro also
    # splits one voice inside a request. Compare every label's own speech;
    # the cues keep their raw labels here (strong groups merge when the
    # project is created). A model error never loses the transcript.
    if primary_backend != 'moss' and speaker_mode != 'single' and shared_audio is not None:
        review_scoped_voiceprints(cues, shared_audio, legacy, runtime_context, paths, speaker_processing,
                                  audit_branch, future=voiceprint_future, source_rows=segments)
    last_good_result.optional(lambda: save_speaker_evidence(speaker_audit_root, "final", legacy.serialize_cues(cues)),
                              None, legacy, step='speaker_evidence')
    speaker_processing['stages']['final_cues'] = label_summary(cues)
    legacy.record_run_event('speaker_identity_stages', **speaker_processing)
    legacy.record_run_event("display_overlap_classification", pairs=overlap_audit)
    stage_index += 1
    model_statuses = _model_stage_summary(legacy)
    legacy.record_run_event("model_summary", models=model_statuses)
    coverage_filter = copy.deepcopy(runtime_context.speaker_recovery.get("coverage_filter"))
    raw_candidates = runtime_context.speaker_recovery.get("raw_segments", [])
    if raw_candidates:
        mai_receipts={k:v for k,v in runtime_context.speaker_recovery.items() if k in ('segment_reassignments','mai_boundary_review')}
        runtime_context.speaker_recovery = candidate_snapshot(
            raw_candidates, {segment.speaker for segment in segments}, runtime_context.expected_speakers,source=speaker_mode,
        )
        # Refresh candidate roles without discarding the actual diarization
        # execution/failure receipt captured before downstream timing stages.
        runtime_context.speaker_recovery['processing'] = speaker_processing
        runtime_context.speaker_recovery.update(mai_receipts)
        runtime_context.speaker_recovery['allow_raw_recovery'] = primary_backend == 'moss'
        if coverage_filter is not None:
            runtime_context.speaker_recovery['coverage_filter'] = coverage_filter
            if coverage_filter.get('needs_confirmation'):
                runtime_context.speaker_recovery['needs_confirmation'] = True
        if speaker_processing.get('backend') == 'ecapa':
            runtime_context.speaker_recovery['needs_confirmation'] = True
            if 'S00' in runtime_context.speaker_recovery['roles']:
                runtime_context.speaker_recovery['roles']['S00'] = 'game'
                runtime_context.speaker_recovery['reasons']['S00'] = '真实语音身份不确定；完整 API 文字保留，可恢复或手动归属'
        if speaker_processing.get('status') == 'failed':
            runtime_context.speaker_recovery['needs_confirmation'] = True
        if runtime_context.speaker_recovery["needs_confirmation"]:
            # 2026-11-22 (user, 1 h stream): with 区分说话人 off the single
            # lane is the user's choice; who spoke is a note, not a problem.
            from twobyteasr.recognition.speaker_strategy import speakers_turned_off
            one_lane = speakers_turned_off(runtime_context.asr_settings_snapshot or legacy.RUNTIME_SETTINGS)
            legacy.add_review_item(
                0.0, "说话人需要确认", confirmation_message(runtime_context.speaker_recovery), priority=3,
                **({'severity': 'info'} if one_lane else {}),
            )
    return complete_media_run(
        cues=cues,
        segments=segments,
        timeline_fps=timeline_fps,
        file_index=file_index,
        file_total=file_total,
        started=started,
        audio_seconds=audio_seconds,
        txt_path=txt_path,
        srt_path=srt_path,
        stage_index=stage_index,
        stage_total=stage_total,
        legacy=legacy,
        runtime_context=runtime_context,
        include_srt=str(getattr(legacy, "FIRERED_ASR_BACKEND", "local")) != "off",
        model_statuses=model_statuses,
        review_classification=fused_review_counts,
        real_three_source_cues=real_three_source_cues,
        cache_owners={
            "firered_primary": primary_backend.upper() if primary_backend.startswith('vibevoice_') else "FireRed" if not firered_failed else "MOSS_DEGRADED",
            "final_timing": timing_owner,
        },
    )


def main(legacy):
    print("MOSS + FireRedVAD + FireRedASR2-AED + Qwen3 字幕生成器")
    print(f"[运行配置] {legacy.RUNTIME_SETTINGS_PATH}")
    print(
        "[模型] "
        f"Qwen3-ASR={legacy.QWEN_ASR_MODEL} | "
        f"校对={legacy.LLM_MODEL} | 断句={legacy.GROUP_LLM_MODEL}"
    )
    for warning in legacy.RUNTIME_SETTINGS_WARNINGS:
        print(f"[配置警告] {warning}")
    try:
        startup_self_test = legacy.run_startup_self_test()
    except Exception as exc:
        print(f"\n[启动自测失败] {exc}")
        legacy.pause_exit(1)
    print(
        f"[启动自测通过] {startup_self_test['id']}："
        f"{startup_self_test['checks']} 项关键护栏正常"
    )
    try:
        from twobyteasr.app.ui import run_desktop_app
    except ImportError as exc:
        print(f"\n[界面依赖缺失] {exc}")
        print("请运行 setup_environment.bat 安装 PySide6 与 Qt 图标库。")
        legacy.pause_exit(1)
    exit_code = run_desktop_app(legacy, sys.modules[__name__], startup_self_test)
    legacy.pause_exit(exit_code)
