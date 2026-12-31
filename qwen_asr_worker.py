"""Canonical isolated Qwen3-ASR launcher used by source and frozen runs."""
from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import sys
import time
from pathlib import Path


def _emit(event: str, **payload: object) -> None:
    print("[2BYTEASR_QWEN3_ASR] " + json.dumps({"event": event, **payload}, ensure_ascii=False), flush=True)


def _atomic_write(path: Path, payload: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    from twobyteasr.storage.atomic_files import replace_atomic
    replace_atomic(temporary, path)      # waits while a virus scanner holds the last answer


def main(cache=None) -> None:
    # numpy and scipy each load OpenBLAS, which commits about 24 MB per CPU
    # thread at import (1.5 GB on a 32-thread CPU). The audio features and the
    # model run in torch; nothing here uses that BLAS (2026-10-15).
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model-dir", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if root.name == 'workers':
        root = root.parent
    # Import app Python sources after this role's site-packages, never the
    # frozen GUI's binary extensions ahead of the managed environment.
    if str(root) not in sys.path:
        sys.path.append(str(root))
    from twobyteasr.recognition.qwen_runtime_compat import prepare_qwen_import
    prepare_qwen_import()
    import torch
    from qwen_asr import Qwen3ASRModel
    from twobyteasr import read_only_weights
    from twobyteasr.model_integrity import verify_model_files

    if cache is None or cache.key is None:
        verify_model_files("qwen_asr", Path(args.model_dir), root=root)
    if not torch.cuda.is_available():
        raise RuntimeError("Qwen3-ASR requires CUDA")
    import numpy as np
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    if cache is not None:
        from twobyteasr.recognition.resident_protocol import apply_windows
        apply_windows(manifest)
    jobs = manifest.get("jobs", [])
    policy = manifest.get("policy", {})
    if policy.get("version") != "qwen-worker-shared-float32-v1" or policy.get("audio_format") != "float32-mono-npy-v1":
        raise RuntimeError("Unsupported Qwen worker input protocol")
    batch_size = int(policy.get("batch_size", 0))
    max_new_tokens = int(policy.get("max_new_tokens", 0))
    sample_rate = int(policy.get("sample_rate", 0))
    if not 1 <= batch_size <= 12 or not 1 <= max_new_tokens <= 4096 or sample_rate != 16000:
        raise RuntimeError("Invalid Qwen worker generation policy")
    # Spoken language for every window: "Chinese", "Japanese", "English", "Korean",
    # "Spanish", "German", "French", "Portuguese", "Italian", "Russian" (2026-10-19),
    # or None to let Qwen3-ASR identify it. Policies without the key keep the Chinese default.
    language = policy.get("language", "Chinese")
    if language not in {None, "Chinese", "Japanese", "English", "Korean", "Spanish", "German", "French",
                        "Portuguese", "Italian", "Russian"}:
        raise RuntimeError("Invalid Qwen worker language")
    allowed_languages = {None, "Chinese", "Japanese", "English", "Korean", "Spanish", "German", "French",
                         "Portuguese", "Italian", "Russian"}
    if any(job.get('language', language) not in allowed_languages for job in jobs):
        raise RuntimeError('Invalid Qwen window language')
    if not jobs:
        raise RuntimeError("Qwen3-ASR manifest is empty")
    load_started = time.perf_counter()
    _emit("loading", python=sys.executable, model_path=str(Path(args.model_dir).resolve()), pid=os.getpid())
    # 2026-10-15: on Windows the safetensors shards are mapped read-only
    # (twobyteasr/read_only_weights.py); the loader is the official one.
    def load_weights():
        return read_only_weights.load(torch, lambda: Qwen3ASRModel.from_pretrained(
            str(args.model_dir), local_files_only=True,
            dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
            device_map="cuda:0", max_inference_batch_size=batch_size, max_new_tokens=max_new_tokens,
        ), lambda loaded: [loaded.model],
            report=lambda error_type, detail: _emit("read_only_load_failed", error_type=error_type, detail=detail))
    key = (args.model_dir,language,batch_size,max_new_tokens)
    model, weights_loader = cache.acquire(key,load_weights) if cache is not None else load_weights()
    missing_budget = object()
    initial_budget = getattr(model, "max_new_tokens", missing_budget)
    load_ms = (time.perf_counter() - load_started) * 1000.0
    _emit("loaded", elapsed_ms=round(load_ms, 3), weights_loader=weights_loader)
    generated = []
    from twobyteasr.recognition.qwen_generation import (
        generation_incomplete, generation_measure, initial_token_budget, join_overlap, retry_token_budget,
    )
    from twobyteasr.recognition.prompt_echo import kind as prompt_echo_kind, second_is_better
    cancel_file = Path(policy['cancel_file']) if policy.get('cancel_file') else None
    if policy.get('generation_evidence'):
        original_generate = model.model.generate
        def measured_generate(*a, **kw):
            value = original_generate(*a, **kw)
            sequences = getattr(value, 'sequences', value)
            prefix = int(kw['input_ids'].shape[-1])
            eos = model.model.generation_config.eos_token_id
            for ids in sequences[:, prefix:].detach().cpu().tolist():
                generated.append(generation_measure(ids, eos_ids=eos,
                    limit=int(kw.get('max_new_tokens', model.max_new_tokens)), input_tokens=prefix))
            return value
        model.model.generate = measured_generate

    def decode(audio, jobs, budget):
        if cancel_file is not None and cancel_file.exists():
            raise RuntimeError('Qwen recognition cancelled; partial checkpoint retained')
        generated.clear()
        model.max_new_tokens = budget
        values = model.transcribe(audio=audio,
            context=[str(job.get('context') or '') for job in jobs],
            language=[job.get('language', language) for job in jobs], return_time_stamps=False)
        if len(values) != len(jobs) or (policy.get('generation_evidence') and len(generated) != len(jobs)):
            raise RuntimeError('Qwen generation evidence/window mapping mismatch')
        if any(not isinstance(getattr(value, "text", None), str) for value in values):
            raise RuntimeError("Qwen generation window missing transcript text")
        return values, generated[:]

    try:
        results = []
        inference_started = time.perf_counter()
        for offset in range(0, len(jobs), batch_size):
            if cancel_file is not None and cancel_file.exists():
                raise RuntimeError('Qwen recognition cancelled; partial checkpoint retained')
            batch = jobs[offset:offset + batch_size]
            audio = []
            for job in batch:
                from twobyteasr.recognition.worker_pcm import float_window
                if cache is None and "sample_offset" not in job:
                    pcm = np.load(job["path"],allow_pickle=False)
                else:
                    count = int(job["samples"]) if "sample_offset" in job else None
                    pcm = float_window(job["path"],job.get("sample_offset",0),count,sample_rate)
                if pcm.dtype != np.float32 or pcm.ndim != 1 or not np.isfinite(pcm).all():
                    raise RuntimeError("Qwen input is not finite mono float32 PCM")
                if pcm.size != int(job["samples"]) or hashlib.sha256(memoryview(pcm)).hexdigest() != job["pcm_sha256"]:
                    raise RuntimeError("Qwen PCM fingerprint mismatch")
                audio.append((pcm, sample_rate))
            budget = max(initial_token_budget(job['samples'] / sample_rate, job.get('language', language),
                                              max_new_tokens) for job in batch)
            values, measures = decode(audio, batch, budget)
            for row_index, (job, value) in enumerate(zip(batch, values)):
                measure = measures[row_index] if measures else None
                recovered_text = None
                if generation_incomplete(measure):
                    previous = dict(measure)
                    budget = retry_token_budget(job['end']-job['start'], measure['max_new_tokens'])
                    if measure['token_limit_reached'] and not measure['repetition_loop'] and budget > measure['max_new_tokens']:
                        retried, retry_measures = decode([audio[row_index]], [job], budget)
                        value, measure = retried[0], dict(retry_measures[0], retry_count=1, initial=previous)
                    pcm = audio[row_index][0]
                    if generation_incomplete(measure) and pcm.size >= 8 * sample_rate:
                        midpoint, pad = pcm.size // 2, sample_rate
                        windows = [pcm[:midpoint + pad], pcm[midpoint - pad:]]
                        part_budget = min(1024, max(initial_token_budget(window.size / sample_rate,
                            job.get('language', language), max_new_tokens) for window in windows) + 64)
                        # Decode sequentially so padded retries cannot double the
                        # normal batch's memory requirement.
                        halves = [decode([(window, sample_rate)], [job], part_budget) for window in windows]
                        parts = [evidence[0] for _, evidence in halves]
                        part_lang = [getattr(result[0], 'language', '') for result, _ in halves]
                        if not any(generation_incomplete(part) for part in parts) and part_lang[0] == part_lang[1]:
                            recovered_text = join_overlap(*(str(getattr(result[0], 'text', '') or '')
                                for result, _ in halves), part_lang[0] or job.get('language', language))
                        measure = dict(measure, split_recovery=dict(parts=parts,
                            overlap_samples=2 * pad, outcome='joined' if recovered_text else 'unresolved'))
                        if recovered_text:
                            measure.update(token_limit_reached=False, repetition_loop=False,
                                eos_observed=True, stop_reason='joined_complete_windows',
                                output_tokens=sum(part['output_tokens'] for part in parts))
                text = recovered_text or str(getattr(value, "text", "") or "").strip()
                echo = {}
                found = prompt_echo_kind(text, job.get('context'))
                if found:
                    # The prompt itself came back, or the file name alone. Listen again without the prompt.
                    second, second_measures = decode([audio[row_index]], [dict(job, context='')],
                        initial_token_budget(job['samples'] / sample_rate, job.get('language', language), max_new_tokens))
                    second_text = str(getattr(second[0], "text", "") or "").strip()
                    better = second_is_better(found, text, second_text)
                    # Lengths only: the prompt may hold the user's private names.
                    echo = dict(prompt_echo=dict(kind=found, letters=len(text), second_letters=len(second_text),
                                                 used='second' if better else 'first'))
                    if better:
                        value, text = second[0], second_text
                        measure = second_measures[0] if second_measures else None
                try:
                    confidence = float(getattr(value, "confidence", 0.0)) if text else 0.0
                except (TypeError, ValueError):
                    confidence = 0.0
                results.append({"segment_id": int(job["segment_id"]), "text": text,
                    "language": str(getattr(value, "language", "") or ""),
                    "confidence": confidence, "start": job["start"], "end": job["end"],
                    "samples": job["samples"], "pcm_sha256": job["pcm_sha256"],
                    "context_sha256": hashlib.sha256(str(job.get("context") or "").encode("utf8")).hexdigest(),
                    "request_language": job.get('language', language), **echo,
                    **({'generation':dict(measure, input_seconds=job['samples']/sample_rate,
                         actual_language=str(getattr(value,'language','') or ''),
                         coverage=[job['start'],job['end']])} if measure else {})})
            if policy.get('checkpoint'):
                _atomic_write(Path(args.output).with_suffix('.partial.json'),
                              {'results': results, 'policy': policy, 'complete': False})
            _emit('batch_completed', completed=len(results), total=len(jobs))
        inference_ms = (time.perf_counter() - inference_started) * 1000.0
        _atomic_write(Path(args.output), {"results": results, "policy": policy, "python": sys.executable, "pid": os.getpid(),
            "torch_version": torch.__version__, "dtype": str(model.model.dtype) if hasattr(model, "model") else "unrecorded",
            "load_ms": round(load_ms, 3), "inference_ms": round(inference_ms, 3)})
        _emit("completed", raw_result_count=len(results), parsed_result_count=sum(bool(item.get("text")) for item in results), inference_ms=round(inference_ms, 3))
    finally:
        if initial_budget is missing_budget:
            if hasattr(model,"max_new_tokens"):
                del model.max_new_tokens
        else:
            model.max_new_tokens = initial_budget
        if policy.get('generation_evidence'):
            model.model.generate = original_generate
        generated.clear()
        del model
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


if __name__ == "__main__":
    try:
        if "--resident" in sys.argv:
            worker_root = Path(__file__).resolve().parent
            sys.path.append(str(worker_root.parent if worker_root.name == "workers" else worker_root))
            from twobyteasr.recognition.resident_protocol import serve
            serve(main)
        else:
            main()
    except Exception as exc:
        _emit("failed", error_type=type(exc).__name__, detail=str(exc))
        raise SystemExit(1)
