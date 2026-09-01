"""Canonical isolated FireRedASR2-AED launcher used by source and frozen runs."""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import time
from pathlib import Path


def _emit(event: str, **payload: object) -> None:
    print("[2BYTEASR_FIRERED_AED] " + json.dumps({"event": event, **payload}, ensure_ascii=False), flush=True)


def _install_forced_align_dtype_probe(torch):
    """Record and repair the real torchaudio forced_align boundary when present."""
    try:
        import torchaudio.functional as functional
    except Exception:
        return None
    original = getattr(functional, "forced_align", None)
    if not callable(original):
        return None

    def wrapped(log_probs, targets, *args, **kwargs):
        payload = {
            "log_probs_dtype": str(getattr(log_probs, "dtype", "")),
            "log_probs_device": str(getattr(log_probs, "device", "")),
            "targets_dtype": str(getattr(targets, "dtype", "")),
            "targets_device": str(getattr(targets, "device", "")),
        }
        _emit("align_dtype", **payload)
        allowed = {torch.float16, torch.float32, torch.float64}
        if getattr(log_probs, "dtype", None) not in allowed:
            log_probs = log_probs.float()
            _emit("align_dtype_cast", from_dtype=payload["log_probs_dtype"], to_dtype=str(log_probs.dtype))
        return original(log_probs, targets, *args, **kwargs)

    functional.forced_align = wrapped
    return functional, original


def _atomic_write(path: Path, payload: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model-dir", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    source = root / "third_party" / "FireRedASR2S"
    sys.path.insert(0, str(source))
    import torch
    from twobyteasr.model_integrity import verify_model_files
    from fireredasr2s.fireredasr2 import FireRedAsr2, FireRedAsr2Config

    verify_model_files("firered_aed", Path(args.model_dir), root=root)
    if not torch.cuda.is_available():
        raise RuntimeError("FireRedASR2-AED requires CUDA")
    jobs = json.loads(Path(args.manifest).read_text(encoding="utf-8")).get("jobs", [])
    if not jobs:
        raise RuntimeError("FireRedASR2-AED manifest is empty")
    model = None
    dtype_probe = None
    original_bf16_check = None
    try:
        load_started = time.perf_counter()
        _emit("loading", python=sys.executable, model_path=str(Path(args.model_dir).resolve()), pid=os.getpid())
        # FireRed's config selects BF16 on newer CUDA cards, while torchaudio
        # forced_align accepts FP16/FP32/FP64 log-probabilities only.
        original_bf16_check = getattr(torch.cuda, "is_bf16_supported", None)
        if callable(original_bf16_check):
            torch.cuda.is_bf16_supported = lambda *args, **kwargs: False
        dtype_probe = _install_forced_align_dtype_probe(torch)
        config = FireRedAsr2Config(
            use_gpu=True, use_half=True, beam_size=3, nbest=1,
            decode_max_len=0, softmax_smoothing=1.25,
            aed_length_penalty=0.6, eos_penalty=1.0, return_timestamp=True,
        )
        model = FireRedAsr2.from_pretrained("aed", str(args.model_dir), config)
        try:
            parameter = next(model.model.parameters())
            _emit("model_dtype", dtype=str(parameter.dtype), device=str(parameter.device))
        except Exception:
            pass
        _emit("loaded", elapsed_ms=round((time.perf_counter() - load_started) * 1000.0, 3))
        results = []
        inference_started = time.perf_counter()
        for job in jobs:
            value = model.transcribe([str(job.get("segment_id"))], [str(job["path"])])[0]
            timestamps = []
            for item in value.get("timestamp") or []:
                if len(item) < 3:
                    continue
                token, start, end = item[0], float(item[1]), float(item[2])
                if str(token).strip() and end > start:
                    timestamps.append({"text": str(token), "start": start, "end": end})
            results.append({
                "segment_id": int(job["segment_id"]),
                "text": str(value.get("text") or ""),
                "confidence": float(value.get("confidence", 0.0) or 0.0),
                "timestamp": timestamps,
            })
        if not any(item.get("timestamp") or item.get("text") for item in results):
            raise RuntimeError("FireRedASR2-AED returned no parsed output")
        _atomic_write(Path(args.output), {"results": results, "load_ms": round((time.perf_counter() - load_started) * 1000.0, 3), "inference_ms": round((time.perf_counter() - inference_started) * 1000.0, 3)})
        _emit("completed", raw_result_count=len(results), parsed_segment_count=sum(bool(item.get("timestamp") or item.get("text")) for item in results))
    finally:
        if dtype_probe is not None:
            functional, original = dtype_probe
            functional.forced_align = original
        if original_bf16_check is not None:
            torch.cuda.is_bf16_supported = original_bf16_check
        if model is not None:
            del model
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        _emit("failed", error_type=type(exc).__name__, detail=str(exc))
        raise SystemExit(1)
