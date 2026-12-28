"""Isolated Cohere Transcribe 2 worker (the ``cohere`` runtime: Python 3.12, Transformers 5.27) (2026-12-08).

Two tasks on the shared task PCM (float32 mono 16 kHz NPY, as the aligner workers read it):

``--task transcribe``
    Each job is one window of at most 30 s, cut by the caller at pauses. The
    result keeps the text and the model's own token times on the window's
    clock (80 ms steps for Japanese, see ``cohere_units``).

``--task align``
    Each job is one known text against one window: the same manifest and
    receipt rows as ``qwen_aligner_worker.py`` and ``mfa_aligner_worker.py``
    (``twobyteasr.recognition.cohere_units.align_row``). The encoder runs
    once per window; nothing is decoded.

Japanese only for now (the caller sends other languages elsewhere). Models
load from the local folder only; Transformers 5 never enters the main runtime.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

PROTOCOL = "cohere-units-v1"
REPOSITORIES = {"cohere_transcribe": "CohereLabs/cohere-transcribe-2.0",
                "cohere_transcribe_nano": "CohereLabs/cohere-transcribe-2.0-nano"}
LANGUAGE_CODES = {"Japanese": "ja"}
SAMPLE_RATE = 16000
# One batch: at most this many windows and this much audio.
BATCH_WINDOWS = 8
BATCH_SECONDS = 240.0
# Progress is reported per batch; a full batch takes minutes on a slow CPU.
CPU_BATCH_WINDOWS = 2
MARKERS = {"transcribe": "[2BYTEASR_COHERE] ", "align": "[2BYTEASR_COHERE_ALIGNER] "}
_marker = MARKERS["transcribe"]


def _emit(event: str, **payload: object) -> None:
    print(_marker + json.dumps({"event": event, **payload}, ensure_ascii=False), flush=True)


def _atomic_write(path: Path, payload: object) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    from twobyteasr.storage.atomic_files import replace_atomic
    replace_atomic(temporary, path)      # waits while a virus scanner holds the last answer


def batches(items: list, seconds, windows: int = BATCH_WINDOWS) -> list[list]:
    """``items`` in order, grouped under ``windows`` and ``BATCH_SECONDS`` (``seconds(item)`` each)."""
    out, current, total = [], [], 0.0
    for item in items:
        length = float(seconds(item))
        if current and (len(current) >= windows or total + length > BATCH_SECONDS):
            out.append(current)
            current, total = [], 0.0
        current.append(item)
        total += length
    if current:
        out.append(current)
    return out


class Engine:
    def __init__(self, model_dir: str):
        import torch
        from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() and not os.environ.get("2BYTEASR_CPU_ONLY") else "cpu"
        began = time.perf_counter()
        self.processor = AutoProcessor.from_pretrained(model_dir, local_files_only=True)
        self.model = AutoModelForSpeechSeq2Seq.from_pretrained(
            model_dir, local_files_only=True,
            dtype=torch.bfloat16 if self.device == "cuda" else torch.float32).to(self.device).eval()
        self.load_ms = (time.perf_counter() - began) * 1000.0

    def _inputs(self, clips, language):
        return self.processor.apply_transcription_request(clips, language=language).to(
            self.model.device, dtype=self.model.dtype)

    def transcribe(self, clips, language) -> list[dict]:
        """One ``{"text", "chunks", ...}`` per clip: decoded text with its token times."""
        inputs = self._inputs(clips, language)
        with self.torch.inference_mode():
            outputs = self.model.generate(**inputs, return_alignment_logits=True)
        texts = self.processor.decode(outputs.sequences, skip_special_tokens=True)
        return self.processor.align_word_timestamps(
            texts, outputs.alignment_logits, inputs.attention_mask, language=language,
            audio_chunk_index=inputs.audio_chunk_index)

    def align(self, clips, texts, language) -> list[dict]:
        """One ``{"text", "chunks", ...}`` per clip: the times of the given text."""
        inputs = self._inputs(clips, language)
        with self.torch.inference_mode():
            encoded = self.model.model.encoder(inputs.input_features, attention_mask=inputs.attention_mask,
                                               output_hidden_states=True)
            logits = self.model.get_alignment_logits(encoded, inputs.input_features, inputs.attention_mask)
        return self.processor.align_word_timestamps(
            list(texts), logits, inputs.attention_mask, language=language,
            audio_chunk_index=inputs.audio_chunk_index)

    def run(self, call, clips, *extra):
        """``call`` on the batch; a batch that fails runs one clip at a time (``Exception`` where one fails)."""
        try:
            results = call(clips, *extra)
            if len(results) == len(clips):
                return results
        except Exception as exc:  # noqa: BLE001 - one bad window must not lose the batch
            if len(clips) == 1:
                return [exc]
            if self.device == "cuda":
                self.torch.cuda.empty_cache()
        out = []
        for index, clip in enumerate(clips):
            try:
                single = call([clip], *[[value[index]] if isinstance(value, list) else value for value in extra])
                out.append(single[0] if len(single) == 1 else RuntimeError("model returned no result"))
            except Exception as exc:  # noqa: BLE001
                out.append(exc)
                if self.device == "cuda":
                    self.torch.cuda.empty_cache()
        return out


def _json_result(result: dict) -> dict:
    return {"text": str(result.get("text") or ""),
            "chunks": [[str(c["text"]), float(c["timestamp"][0]), float(c["timestamp"][1])]
                       for c in result.get("chunks") or () if c.get("timestamp") and None not in c["timestamp"]],
            "unaligned_words": [list(w) if isinstance(w, (list, tuple)) else w
                                for w in result.get("unaligned_words") or ()],
            "alignment_error": result.get("alignment_error")}


def main() -> None:
    global _marker
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", choices=("transcribe", "align"), required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--model-key", choices=sorted(REPOSITORIES), required=True)
    args = parser.parse_args()
    _marker = MARKERS[args.task]
    sys.stdout.reconfigure(encoding="utf8")
    sys.stderr.reconfigure(encoding="utf8")
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    root = Path(__file__).resolve().parent
    if root.name == "workers":
        root = root.parent
    sys.path.append(str(root))
    import numpy as np
    from twobyteasr import forced_alignment as fa
    from twobyteasr.model_integrity import verify_model_files
    from twobyteasr.recognition import cohere_units

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    policy = manifest.get("policy", {})
    if policy.get("version") != PROTOCOL or policy.get("audio_format") != "float32-mono-npy-v1":
        raise RuntimeError("Unsupported Cohere worker protocol")
    if int(policy.get("sample_rate", 0)) != SAMPLE_RATE:
        raise RuntimeError("Invalid Cohere worker policy")
    audio_spec = manifest.get("audio") or {}
    pcm = np.load(str(audio_spec["path"]), mmap_mode="r", allow_pickle=False)
    if pcm.dtype != np.float32 or pcm.ndim != 1 or pcm.size != int(audio_spec["samples"]):
        raise RuntimeError("Worker input is not the declared mono float32 PCM")
    valid = min(pcm.size, int(audio_spec.get("valid_samples", pcm.size)))
    jobs = manifest.get("jobs") or []
    if not jobs:
        raise RuntimeError("Worker manifest is empty")
    verify_model_files(args.model_key, Path(args.model_dir), root=root)
    _emit("loading", python=sys.executable, model=args.model_dir, pid=os.getpid(), jobs=len(jobs))
    engine = Engine(args.model_dir)
    import torch
    import transformers
    _emit("loaded", device=engine.device, dtype=str(engine.model.dtype), load_ms=round(engine.load_ms, 3),
          transformers=transformers.__version__, torch=torch.__version__)
    started = time.perf_counter()

    def clip(first, last):
        return np.clip(np.asarray(pcm[first:last], dtype=np.float32), -1.0, 1.0)

    results, pending = {}, []
    for job in jobs:
        first = max(0, int(job["window_start_ms"]) * SAMPLE_RATE // 1000)
        last = min(valid, int(job["window_end_ms"]) * SAMPLE_RATE // 1000)
        language = str(job.get("language") or "")
        row = {"id": job["id"], "language": language,
               "window_start_ms": int(job["window_start_ms"]), "window_end_ms": int(job["window_end_ms"])}
        if args.task == "align":
            row["text"] = str(job.get("text") or "")
        results[str(job["id"])] = row
        if language not in LANGUAGE_CODES:
            row["status"] = "language_not_supported"
        elif last - first > fa.ALIGNER_MAX_SECONDS * SAMPLE_RATE:
            row["status"] = "window_too_long"
        elif last - first < int(0.08 * SAMPLE_RATE):
            row["status"] = "window_too_short"
        elif args.task == "align" and not fa.content_char_map(row["text"]):
            row["status"] = "no_alignable_text"
        else:
            pending.append((row, first, last))
    done = 0
    by_language: dict[str, list] = {}
    for item in pending:
        by_language.setdefault(item[0]["language"], []).append(item)
    for language, items in by_language.items():
        code = LANGUAGE_CODES[language]
        for group in batches(items, lambda item: (item[2] - item[1]) / SAMPLE_RATE,
                             BATCH_WINDOWS if engine.device == "cuda" else CPU_BATCH_WINDOWS):
            clips = [clip(first, last) for _row, first, last in group]
            if args.task == "align":
                answers = engine.run(engine.align, clips, [row["text"] for row, _f, _l in group], code)
            else:
                answers = engine.run(engine.transcribe, clips, code)
            for (row, first, last), answer in zip(group, answers):
                if isinstance(answer, Exception):
                    row["status"] = "failed" if args.task == "transcribe" else "not_aligned"
                    row["failure_reason"] = f"{type(answer).__name__}: {answer}"[:300]
                    continue
                answer = _json_result(answer)
                if args.task == "align":
                    cohere_units.align_row(row, answer, window_ms=round((last - first) * 1000 / SAMPLE_RATE))
                else:
                    row.update(status="transcribed", text=answer["text"], chunks=answer["chunks"])
            done += len(group)
            _emit("progress", done=done, total=len(pending), language=language,
                  range_start_ms=group[0][0]["window_start_ms"], range_end_ms=group[-1][0]["window_end_ms"])
    inference_ms = (time.perf_counter() - started) * 1000.0
    peak = int(torch.cuda.max_memory_allocated()) if engine.device == "cuda" else 0
    _atomic_write(Path(args.output), {
        "protocol": PROTOCOL, "policy": policy, "task": args.task,
        "results": [results[str(job["id"])] for job in jobs],
        "audio_sha256": audio_spec.get("sha256"), "python": sys.executable, "pid": os.getpid(),
        "device": engine.device, "backend": "cohere-transformers", "dtype": str(engine.model.dtype),
        "torch_version": torch.__version__, "model": REPOSITORIES[args.model_key], "model_key": args.model_key,
        "model_revision": f"transformers {transformers.__version__}",
        "code": f"transformers=={transformers.__version__} CohereAsrV2ForConditionalGeneration",
        "unit_policy": cohere_units.UNIT_POLICY, "model_loaded": True,
        "load_ms": round(engine.load_ms, 3), "inference_ms": round(inference_ms, 3),
        "peak_allocated_vram_bytes": peak})
    _emit("completed", jobs=len(jobs), done=done, inference_ms=round(inference_ms, 3),
          peak_allocated_vram_bytes=peak)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        _emit("failed", error_type=type(exc).__name__, detail=str(exc))
        raise
