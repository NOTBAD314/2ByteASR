"""Cohere Transcribe 2 for Japanese: 主力转写, 文字复核 and 字幕时间轴 (2026-12-08).

The user asked for Cohere Transcribe 2 (released 2026-12-07, Apache-2.0;
``CohereLabs/cohere-transcribe-2.0`` 2B and ``-nano`` 0.45B) as a Japanese
primary or review model, and then for its timestamps to take the timeline
role too (for Japanese they sit on 80 ms steps, see ``cohere_units``). Plan:
``docs/exec-plans/active/2026-12-08-cohere-transcribe-2.md``.

Three uses, one worker (``cohere_asr_worker.py`` in the ``cohere`` runtime,
Transformers 5.27; the GUI process never imports torch):

* ``transcribe``: windows of at most 30 s cut at pauses, decoded with the
  model's own token times. Backends ``cohere_transcribe`` and
  ``cohere_transcribe_nano``.
* ``run_aligner``: forced alignment of known text, with the same jobs and
  receipt rows as ``asr.run_qwen_aligner_worker``. Timeline backends
  ``cohere_aligner`` (2B) and ``cohere_aligner_nano`` (Nano).

Only Japanese is offered: Cohere publishes timing numbers for English,
French and Dutch only, and Japanese is what was asked for and tried here.
Other languages stay with the existing models (the aligner hands them to
Qwen3-ForcedAligner, as MFA does).
"""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

BACKENDS = ("cohere_transcribe", "cohere_transcribe_nano")
# timeline backend -> the model it runs
ALIGNERS = {"cohere_aligner": "cohere_transcribe", "cohere_aligner_nano": "cohere_transcribe_nano"}
ROLE = "cohere"
WORKER = "cohere_asr_worker.py"
PROTOCOL = "cohere-units-v1"
LANGUAGES = frozenset({"Japanese"})
LABELS = {"cohere_transcribe": "Cohere Transcribe 2", "cohere_transcribe_nano": "Cohere Transcribe 2 Nano"}
PENDING_MARKER = ".2byteasr-install-pending.json"
# Windows of the primary / review pass: under the model's own 35 s chunking, cut at pauses.
WINDOW_SECONDS = 29.0


class CohereUnavailableError(RuntimeError):
    """The Cohere runtime or model is not installed."""


def _lock_spec(key: str) -> dict:
    from ..runtime_paths import _load_lock_models, get_runtime_paths
    return _load_lock_models(get_runtime_paths().install_root).get(key) or {}


def model_dir(key: str) -> str | None:
    """The installed folder of ``key`` (every locked file, no pending install), or None."""
    from ..runtime_paths import iter_model_dir_candidates
    spec = _lock_spec(key)
    folder = Path(str(spec.get("path") or "")).name
    required = list(spec.get("required_files") or ())
    if not folder or not required:
        return None
    for candidate in (Path(p) for p in iter_model_dir_candidates(folder)):
        if all((candidate / name).is_file() for name in required) and not (candidate / PENDING_MARKER).exists():
            return str(candidate)
    return None


def runtime_python() -> str | None:
    from ..system.runtime_registry import resolve_runtime_python
    python = resolve_runtime_python(ROLE)
    return python if python and os.path.isfile(python) else None


def installed(key: str) -> bool:
    """The model ``key`` and the runtime are ready."""
    return bool(runtime_python()) and bool(model_dir(key))


def handles(jobs) -> bool:
    """The aligner takes these jobs only when every one is Japanese."""
    return bool(jobs) and all(str(job.get("language") or "") in LANGUAGES for job in jobs)


def missing_message(key: str) -> str:
    parts = []
    if not runtime_python():
        parts.append("独立运行环境")
    if not model_dir(key):
        parts.append("模型文件")
    return (LABELS.get(key, "Cohere Transcribe 2") + " 未安装完整：缺少"
            + "、".join(parts or ["文件"]) + "。请在模型工坊下载，或点击校验并修复。")


def worker_path() -> str:
    from .asr import SCRIPT_DIR
    worker = os.path.join(os.path.abspath(SCRIPT_DIR), WORKER)
    if not os.path.isfile(worker):
        worker = os.path.join(os.path.abspath(SCRIPT_DIR), "workers", WORKER)
    return worker


def worker_timeout(jobs) -> float:
    """Seconds allowed for ``jobs``: an hour, or twice the audio (2B on a CPU needs 77 minutes for 6 hours)."""
    audio = sum(job["window_end_ms"] - job["window_start_ms"] for job in jobs) / 1000
    return max(3600.0, 600.0 + 2 * audio)


def _run_worker(task: str, key: str, audio, jobs: list, on_event=None) -> dict:
    """Run the worker on ``jobs`` (``{id, window_start_ms, window_end_ms, language[, text]}``) and check its receipt."""
    from .alignment_audio import prepare_audio
    from .asr import AUDIO_SAMPLE_RATE, _raise_if_queue_cancelled, _run_isolated_asr_worker
    from ..system.processes import python_utf8_command
    python, source = runtime_python(), model_dir(key)
    if not python or not source:
        raise CohereUnavailableError(missing_message(key))
    worker = worker_path()
    if not os.path.isfile(worker):
        raise RuntimeError(f"Cohere worker missing: {worker}")
    policy = {"version": PROTOCOL, "audio_format": "float32-mono-npy-v1", "sample_rate": AUDIO_SAMPLE_RATE}
    jobs = [dict(job, id=str(job["id"])) for job in jobs]
    with tempfile.TemporaryDirectory(prefix="cohere_worker_") as temp_dir:
        audio_spec = prepare_audio(audio, temp_dir, check=_raise_if_queue_cancelled, jobs=jobs)
        manifest = os.path.join(temp_dir, "manifest.json")
        output = os.path.join(temp_dir, "results.json")
        Path(manifest).write_text(json.dumps({"policy": policy, "jobs": jobs, "audio": audio_spec},
                                             ensure_ascii=False), encoding="utf-8")
        payload = _run_isolated_asr_worker(
            python_utf8_command([python, "-I", worker, "--task", task, "--manifest", manifest, "--output", output,
                                 "--model-dir", source, "--model-key", key]),
            output, model_id="COHERE-ALIGNER" if task == "align" else key, audio_input="shared_audio",
            model_path=source, entrypoint=WORKER, event_handler=on_event, timeout_seconds=worker_timeout(jobs))
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list) or [str(row.get("id")) for row in results] != [job["id"] for job in jobs]:
        raise RuntimeError("Cohere worker 返回的任务缺失、重复或乱序")
    if (payload.get("policy") != policy or payload.get("audio_sha256") != audio_spec.get("sha256")
            or payload.get("protocol") != PROTOCOL or payload.get("task") != task):
        raise RuntimeError("Cohere worker 回执与输入不一致")
    if task == "align":
        for job, row in zip(jobs, results):
            if row.get("text") != job["text"]:
                raise RuntimeError("Cohere 对齐 worker 改写了输入文字")
    return payload


def transcribe(backend: str, audio, regions, context) -> list[dict]:
    """Primary / review rows for Japanese audio: one per sentence, with the model's token times."""
    from ..subtitle_rules.language_rules import normalize_language
    from . import cohere_units
    from .asr import _raise_if_queue_cancelled, build_qwen_asr_chunks
    from .cache import record_run_event
    if backend not in BACKENDS:
        raise ValueError(f"未知的 Cohere 模型：{backend}")
    if normalize_language(context.requested_language) != "ja":
        raise ValueError(LABELS[backend] + " 目前只用于已指定或已确认为日语的音频。")
    _raise_if_queue_cancelled()
    chunks = build_qwen_asr_chunks(audio, regions, chunk_seconds=WINDOW_SECONDS, max_merge_gap_seconds=1.0)
    jobs = [dict(id=f"w{index:05d}", window_start_ms=max(0, round(float(chunk["start"]) * 1000)),
                 window_end_ms=round(float(chunk["end"]) * 1000), language="Japanese")
            for index, chunk in enumerate(chunks)]
    jobs = [job for job in jobs if job["window_end_ms"] > job["window_start_ms"]]
    if not jobs:
        return []
    from .pipeline_activity import announce_device, model_windows
    label = LABELS[backend]
    with model_windows(backend, label, len(jobs)) as step:
        def on_event(event):
            if event.get("event") == "loaded":
                announce_device(label, event.get("device"), len(jobs))
            elif event.get("event") == "progress":
                step(event.get("done") or 0)
        payload = _run_worker("transcribe", backend, audio, jobs, on_event)
    from .asr_request_budget import gap
    rows, failed = [], 0
    for index, row in enumerate(payload["results"]):
        if row.get("status") != "transcribed":
            failed += 1
            rows.append(gap(row['window_start_ms']/1000., row['window_end_ms']/1000.,
                            index, len(jobs), backend, row.get('status') or 'request_failed'))
            continue
        rows.extend(cohere_units.transcription_rows(
            row.get("text"), row.get("chunks"), start=row["window_start_ms"] / 1000,
            end=row["window_end_ms"] / 1000, source=backend))
    record_run_event("cohere_transcription", model=backend, device=payload.get("device"),
                     requested_language="ja", windows=len(jobs), windows_failed=failed, segments=len(rows)-failed,
                     token_timed=sum(1 for row in rows if row.get("timing_precision") == "token"),
                     load_ms=payload.get("load_ms"), inference_ms=payload.get("inference_ms"),
                     peak_allocated_vram_bytes=payload.get("peak_allocated_vram_bytes"))
    if not any(str(row.get("text") or "").strip() for row in rows):
        raise RuntimeError(LABELS[backend] + " 没有返回文字，请展开原始日志查看详情。")
    return rows


def run_aligner(audio, jobs, *, backend: str = "cohere_aligner") -> dict:
    """Same jobs and result rows as ``asr.run_qwen_aligner_worker``, timed by the model of ``backend``."""
    from .alignment_audio import bounded_jobs
    from .alignment_checkpoints import run_cached
    from .asr import _raise_if_queue_cancelled
    from . import cohere_units
    key = ALIGNERS[backend]
    if not installed(key):
        raise CohereUnavailableError(missing_message(key))
    jobs = bounded_jobs(jobs)
    revision = str(_lock_spec(key).get("revision") or "")
    return run_cached(audio, jobs, identity=dict(engine="cohere", protocol=PROTOCOL, model=key, revision=revision,
                                                 unit_policy=cohere_units.UNIT_POLICY),
                      runner=lambda missing: _run_worker("align", key, audio, missing),
                      check=_raise_if_queue_cancelled)
