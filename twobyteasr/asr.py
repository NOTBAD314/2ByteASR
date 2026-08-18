"""asr stage implementation extracted from subtitle_core."""

import base64
import ast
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
from concurrent.futures import ThreadPoolExecutor, as_completed

# The core owns runtime configuration; these imports preserve the existing public contract.
from subtitle_core import *  # noqa: F401,F403
from twobyteasr.runtime import get_runtime_context
from twobyteasr.service import CancelledError
from twobyteasr.processes import hidden_subprocess_kwargs, stop_process_tree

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
    'align_qwen_transcript_segments',
    'transcribe_qwen_aligner_reference',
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
]


_SESSION_LOCK = threading.RLock()
_SESSION_ENABLED = False
_SESSION_QWEN_MODEL = None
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
    from twobyteasr.hardware import detect_cuda_runtime

    return detect_cuda_runtime().ready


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


def begin_local_asr_session():
    """Keep reusable local models alive until the current media queue finishes."""
    global _SESSION_ENABLED
    with _SESSION_LOCK:
        _SESSION_ENABLED = True


def end_local_asr_session():
    """Release queue-owned models on success, failure, or cancellation."""
    global _SESSION_ENABLED, _SESSION_QWEN_MODEL
    with _SESSION_LOCK:
        model = _SESSION_QWEN_MODEL
        _SESSION_QWEN_MODEL = None
        _SESSION_ENABLED = False
    if model is None:
        return
    del model
    import gc
    import torch

    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
    print("   [模型会话] 已释放队列复用的 Qwen3-ASR 模型。")


def _reuse_or_remember_qwen_model(model):
    global _SESSION_QWEN_MODEL
    with _SESSION_LOCK:
        if _SESSION_ENABLED:
            _SESSION_QWEN_MODEL = model
    return model


def _session_qwen_model():
    with _SESSION_LOCK:
        if _SESSION_ENABLED and _SESSION_QWEN_MODEL is not None:
            print("   [模型复用] 沿用本批已加载的 Qwen3-ASR。")
            return _SESSION_QWEN_MODEL
    return None


def _qwen_model_is_session_owned(model):
    with _SESSION_LOCK:
        return _SESSION_ENABLED and model is _SESSION_QWEN_MODEL

def load_qwen_asr_model():
    """只加载依赖锁指定且通过完整性校验的本地 Qwen3-ASR。"""
    import torch
    from qwen_asr import Qwen3ASRModel
    from twobyteasr.model_integrity import verify_model_files

    if not _cuda_runtime_ready():
        print("   [警告] Qwen3-ASR 1.7B 需要 CUDA，本次跳过第三套文字参考。")
        return None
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
            return _reuse_or_remember_qwen_model(
                Qwen3ASRModel.from_pretrained(
                    local_source,
                    local_files_only=True,
                    **model_kwargs,
                )
            )
        except Exception as exc:
            errors.append(f"本地目录: {exc}")
            print("   Qwen3-ASR 本地目录不可用或完整性校验失败。")

    if not local_source:
        errors.append("本地模型: 未找到完整的固定版本")
        print("   Qwen3-ASR 本地模型不完整；请重新运行 download_models.bat。")

    print(
        "   [警告] Qwen3-ASR 1.7B 加载失败，本次仍可沿用 FireRed/MOSS：\n"
        + "\n".join(errors)
    )
    return None


def resolve_qwen_asr_local_source():
    """返回完整的项目内模型目录，不选取未固定版本的用户缓存。"""
    env_dir = os.environ.get("2BYTEASR_QWEN3_ASR_DIR", "").strip()
    candidates = []
    if env_dir:
        candidates.append(os.path.expanduser(env_dir))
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


def resolve_qwen_aligner_local_source():
    """Return the pinned local Qwen forced-aligner directory only."""
    env_dir = os.environ.get("2BYTEASR_QWEN3_ALIGNER_DIR", "").strip()
    candidates = [os.path.expanduser(env_dir)] if env_dir else []
    candidates.extend(
        [
            os.path.join(SCRIPT_DIR, "models", "Qwen3-ForcedAligner-0.6B"),
            os.path.join(SCRIPT_DIR, "models", "Qwen", "Qwen3-ForcedAligner-0.6B"),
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


def transcribe_qwen_aligner_reference(audio_source, transcript_segments):
    """Use the pinned Qwen3 forced aligner as an alternative word-timeline backend."""
    backend = str(_legacy_runtime_value("FIRERED_ASR_BACKEND", FIRERED_ASR_BACKEND))
    if backend != "qwen_aligner":
        return []
    import gc
    import torch
    from twobyteasr.model_integrity import verify_model_files

    if not _cuda_runtime_ready():
        print("   [警告] Qwen3 ForcedAligner 需要 CUDA，本次保留 MOSS 粗时间轴。")
        return []
    source = resolve_qwen_aligner_local_source()
    if not source:
        print("   [警告] Qwen3 ForcedAligner 未完整安装；请在模型工坊下载后重试。")
        return []
    owns_audio = isinstance(audio_source, (str, bytes, os.PathLike))
    audio = decode_audio_to_array(audio_source) if owns_audio else audio_source
    aligner = None
    try:
        from qwen_asr import Qwen3ForcedAligner

        verify_model_files("qwen_aligner", source)
        dtype = torch.bfloat16 if _cuda_bf16_supported() else torch.float16
        print("   加载 Qwen3 ForcedAligner 0.6B，生成字/词级时间戳...")
        aligner = Qwen3ForcedAligner.from_pretrained(
            source,
            local_files_only=True,
            device_map="cuda:0",
            dtype=dtype,
        )
        tokens = align_qwen_transcript_segments(
            aligner,
            audio,
            transcript_segments,
            sampling_rate=AUDIO_SAMPLE_RATE,
        )
        print(f"   [完成] Qwen3 ForcedAligner：生成 {len(tokens)} 个时间单元。")
        return tokens
    except CancelledError:
        raise
    except Exception as exc:
        print(f"   [警告] Qwen3 ForcedAligner 失败，保留 MOSS 粗时间轴：{exc}")
        add_review_item(0.0, "时间轴模型失败", str(exc)[:160], priority=2)
        return []
    finally:
        if aligner is not None:
            del aligner
        if owns_audio and audio is not None:
            del audio
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()


def resolve_whisper_local_source():
    """Return the pinned local Whisper large-v3-turbo directory."""
    env_dir = os.environ.get("2BYTEASR_WHISPER_DIR", "").strip()
    candidates = [os.path.expanduser(env_dir)] if env_dir else []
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


def transcribe_whisper_reference(audio_path, speech_regions, shared_audio=None):
    """Produce review chunks with the pinned local Whisper large-v3-turbo model."""
    import gc
    import torch
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
    from twobyteasr.model_integrity import verify_model_files

    source = resolve_whisper_local_source()
    if not source:
        raise RuntimeError("Whisper large-v3-turbo 未完整安装，请先在模型工坊下载。")
    verify_model_files("whisper_turbo", source)
    owns_audio = shared_audio is None
    audio = decode_audio_to_array(audio_path) if owns_audio else shared_audio
    chunks = build_qwen_asr_chunks(audio, speech_regions, AUDIO_SAMPLE_RATE)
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
        batch_size = 4 if device.type == "cuda" else 1
        references = []
        for offset in range(0, len(chunks), batch_size):
            _raise_if_queue_cancelled()
            batch = chunks[offset : offset + batch_size]
            inputs = processor(
                [item["audio"][0] for item in batch],
                sampling_rate=AUDIO_SAMPLE_RATE,
                return_tensors="pt",
                padding=True,
                return_attention_mask=True,
            )
            generation_inputs = {
                "input_features": inputs.input_features.to(device=device, dtype=dtype),
                "language": "zh",
                "task": "transcribe",
            }
            attention_mask = getattr(inputs, "attention_mask", None)
            if attention_mask is not None:
                generation_inputs["attention_mask"] = attention_mask.to(device)
            with torch.inference_mode():
                generated_ids = model.generate(**generation_inputs)
            texts = processor.batch_decode(generated_ids, skip_special_tokens=True)
            for chunk, text in zip(batch, texts):
                cleaned = clean_subtitle_text(text)
                if content_only(cleaned):
                    references.append(
                        {
                            "start": chunk["start"],
                            "end": chunk["end"],
                            "text": cleaned,
                            "source": "whisper-large-v3-turbo",
                        }
                    )
            completed = min(offset + len(batch), len(chunks))
            print(
                f"      [Whisper 进度] {completed}/{len(chunks)} 个短块已处理"
                f"（{device.type.upper()}）",
                flush=True,
            )
        if not references:
            raise RuntimeError("Whisper 没有生成有效文字。")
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
        start = max(0.0, float(chunk.get("start", 0.0)))
        end = max(start + 0.02, float(chunk.get("end", start + 0.02)))
        step = (end - start) / len(pieces)
        for index, piece in enumerate(pieces):
            token_start = start + index * step
            token_end = end if index == len(pieces) - 1 else start + (index + 1) * step
            tokens.append(
                {
                    "text": piece,
                    "start": token_start,
                    "end": max(token_start + 0.01, token_end),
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
    candidates = [os.path.expanduser(env_dir)] if env_dir else []
    candidates.append(os.path.join(SCRIPT_DIR, "models", directory))
    for candidate in candidates:
        if os.path.isfile(os.path.join(candidate, "configuration.json")):
            return candidate
    return ""


def _clean_funasr_text(value):
    text = re.sub(r"<\|[^|>]+\|>", "", str(value or ""))
    return clean_subtitle_text(text)


def _split_text_for_timestamps(text, count):
    units = re.findall(r"[\u3400-\u9fff]|[A-Za-z0-9]+|[^\s]", content_only(text))
    if count <= 0 or not units:
        return []
    if len(units) == count:
        return units
    if count == 1:
        return ["".join(units)]
    result = []
    for index in range(count):
        left = round(index * len(units) / count)
        right = round((index + 1) * len(units) / count)
        result.append("".join(units[left:right]))
    return result


def funasr_timestamp_tokens(result, *, base_start=0.0, source="paraformer"):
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
    valid = [item for item in timestamps if isinstance(item, (list, tuple)) and len(item) >= 2]
    if not valid:
        return []
    supplied = result.get("tokens") or result.get("token")
    if isinstance(supplied, str):
        units = supplied.split()
    elif isinstance(supplied, (list, tuple)):
        units = [str(item) for item in supplied]
    else:
        units = []
    if len(units) != len(valid):
        units = _split_text_for_timestamps(_clean_funasr_text(result.get("text", "")), len(valid))
    tokens = []
    for unit, stamp in zip(units, valid):
        text = _clean_funasr_text(unit)
        start = base_start + max(0.0, float(stamp[0]) / 1000.0)
        end = base_start + max(float(stamp[0]), float(stamp[1])) / 1000.0
        if content_only(text) and end > start:
            tokens.append(
                {
                    "text": text,
                    "start": round(start, 3),
                    "end": round(end, 3),
                    "confidence": 0.82,
                    "source": source,
                }
            )
    return tokens


def _funasr_generate(model, wav_path, model_key):
    options = {"input": wav_path, "cache": {}, "batch_size_s": 60}
    if model_key == "sensevoice":
        options.update(language="auto", use_itn=True)
    elif model_key == "paraformer":
        # FunASR defaults pred_timestamp to False.  Without this flag inference
        # still succeeds and returns text, but no character timeline, which used
        # to be misreported as "主力转写没有生成可用片段".
        options.update(pred_timestamp=True)
    try:
        return model.generate(**options)
    except TypeError:
        return model.generate(input=wav_path)


def _load_funasr_model(model_key):
    import torch
    from funasr import AutoModel
    from twobyteasr.model_integrity import verify_model_files

    source = resolve_funasr_local_source(model_key)
    if not source:
        raise RuntimeError(f"{model_key} 未完整安装，请先在模型工坊下载。")
    verify_model_files(model_key, source)
    device = "cuda:0" if _cuda_runtime_ready() else "cpu"
    return AutoModel(model=source, device=device, disable_update=True), device


def transcribe_funasr_reference(model_key, audio_path, speech_regions, shared_audio=None):
    """Run SenseVoice or Fun-ASR Nano over the same review chunks as Qwen."""
    import gc

    if model_key not in {"sensevoice", "funasr_nano"}:
        raise ValueError(f"Unsupported FunASR review model: {model_key}")
    owns_audio = shared_audio is None
    audio = decode_audio_to_array(audio_path) if owns_audio else shared_audio
    chunks = build_qwen_asr_chunks(audio, speech_regions, AUDIO_SAMPLE_RATE)
    if not chunks:
        return []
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
            rows = _funasr_generate(model, wav_path, model_key) or []
            row = rows[0] if isinstance(rows, list) and rows else rows
            text = _clean_funasr_text(row.get("text", "") if isinstance(row, dict) else "")
            if content_only(text):
                references.append(
                    {
                        "start": chunk["start"],
                        "end": chunk["end"],
                        "text": text,
                        "source": model_key,
                    }
                )
            print(f"      {model_key} 短块 {index}/{len(chunks)}", flush=True)
        if not references:
            raise RuntimeError(f"{model_key} 没有生成有效文字。")
        return references
    finally:
        if model is not None:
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
        model, device = _load_funasr_model("paraformer")
        handle = tempfile.NamedTemporaryFile(prefix="2byteasr_paraformer_", suffix=".wav", delete=False)
        wav_path = handle.name
        handle.close()
        write_pcm16_wav(wav_path, audio)
        print(f"   加载 Paraformer，生成中文时间戳（{device}）...")
        rows = _funasr_generate(model, wav_path, "paraformer") or []
        row = rows[0] if isinstance(rows, list) and rows else rows
        tokens = funasr_timestamp_tokens(row, source="paraformer")
        if not tokens and isinstance(row, dict):
            # Keep Paraformer usable across hub/model revisions which omit CIF
            # timestamps despite the request.  This is explicitly a conservative
            # whole-audio distribution, not claimed as word-level alignment.
            text = _clean_funasr_text(row.get("text", ""))
            pieces = re.findall(
                r"[\u3400-\u9fff]|[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*|[^\s]",
                content_only(text),
            )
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
        print(f"   [警告] Paraformer 时间轴失败，保留 MOSS 粗时间轴：{exc}")
        add_review_item(0.0, "时间轴模型失败", str(exc)[:160], priority=2)
        return []
    finally:
        if model is not None:
            del model
        if wav_path:
            try:
                os.unlink(wav_path)
            except OSError:
                pass
        if owns_audio and audio is not None:
            del audio
        gc.collect()


def build_qwen_asr_context(media_path):
    """只给 Qwen3-ASR 内容类型与文件名，不把 glossary 当强制热词。"""
    media_title = os.path.splitext(os.path.basename(media_path))[0]
    return (
        f"这是中文二次元游戏实况，文件名为《{media_title}》。"
        "请忠实转写实际语音，注意角色、技能和机制专名，"
        "不要凭文件名补写未说内容。"
    )


def build_qwen_asr_chunks(audio, speech_regions, sampling_rate=16000):
    """把 VAD 人声区间合并成短块，避免 Qwen 自回归解码整段长音频。"""
    audio_seconds = len(audio) / sampling_rate
    regions = [
        {
            "start": max(0.0, float(item["start"])),
            "end": min(audio_seconds, float(item["end"])),
        }
        for item in speech_regions
        if float(item["end"]) > float(item["start"])
    ]
    if not regions:
        regions = []
        offset = 0.0
        while offset < audio_seconds:
            regions.append(
                {
                    "start": offset,
                    "end": min(audio_seconds, offset + QWEN_ASR_CHUNK_SECONDS),
                }
            )
            offset += QWEN_ASR_CHUNK_SECONDS

    merged_ranges = []
    current_start = None
    current_end = None
    for region in regions:
        start = region["start"]
        end = region["end"]
        if current_start is None:
            current_start, current_end = start, end
            continue
        if end - current_start > QWEN_ASR_CHUNK_SECONDS:
            merged_ranges.append((current_start, current_end))
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    if current_start is not None:
        merged_ranges.append((current_start, current_end))

    chunks = []
    for start, end in merged_ranges:
        padded_start = max(0.0, start - QWEN_ASR_AUDIO_PAD_SECONDS)
        padded_end = min(audio_seconds, end + QWEN_ASR_AUDIO_PAD_SECONDS)
        left = int(round(padded_start * sampling_rate))
        right = int(round(padded_end * sampling_rate))
        if right <= left:
            continue
        chunks.append(
            {
                "start": padded_start,
                "end": padded_end,
                "audio": (audio[left:right], sampling_rate),
            }
        )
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
    content = choices[0].get("message", {}).get("content", [])
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "".join(
            str(item.get("text", ""))
            for item in content
            if isinstance(item, dict)
        ).strip()
    return ""


def call_qwen_asr_api(audio, context, *, endpoint=None, requests_module=None):
    """Call DashScope or OpenAI-compatible ASR for one short 16 kHz mono chunk."""
    import requests as requests_package
    from twobyteasr.llm_config import (
        qwen_asr_endpoint_from_settings,
        validate_qwen_asr_endpoint,
    )

    runtime_settings = _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
    endpoint = dict(endpoint or qwen_asr_endpoint_from_settings(runtime_settings))
    validate_qwen_asr_endpoint(endpoint)
    requests_module = requests_module or requests_package
    wav_data = _pcm16_wav_bytes(audio)
    protocol = endpoint.get("protocol", "dashscope_multimodal")
    if protocol == "dashscope_multimodal":
        data_uri = "data:audio/wav;base64," + base64.b64encode(wav_data).decode("ascii")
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
                    "enable_lid": True,
                    "enable_itn": True,
                    "language": "zh",
                }
            },
        }
    last_error = None
    for attempt in range(3):
        _raise_if_queue_cancelled()
        try:
            if protocol == "openai_transcription":
                response = requests_module.post(
                    endpoint["url"],
                    headers={"Authorization": f"Bearer {endpoint['api_key']}"},
                    files={"file": ("chunk.wav", wav_data, "audio/wav")},
                    data={
                        "model": endpoint["model"],
                        "prompt": context[:900],
                        "response_format": "json",
                    },
                    timeout=(10, 180),
                )
            else:
                response = requests_module.post(
                    endpoint["url"],
                    headers={
                        "Authorization": f"Bearer {endpoint['api_key']}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                    timeout=(10, 180),
                )
            payload = response.json()
            if response.status_code == 200:
                text = (
                    str(payload.get("text", "")).strip()
                    if protocol == "openai_transcription"
                    else _qwen_api_text(payload)
                )
                if text:
                    return clean_subtitle_text(text)
                raise RuntimeError("ASR API 返回成功，但没有识别文本。")
            code = str(payload.get("code", "") or "")
            message = str(payload.get("message", "") or response.reason or "未知错误")
            last_error = RuntimeError(
                f"ASR API 请求失败（HTTP {response.status_code} / {code or 'no-code'}）：{message}"
            )
            if response.status_code not in {429, 500, 502, 503, 504}:
                break
        except CancelledError:
            raise
        except Exception as exc:
            last_error = exc
        if attempt < 2:
            time.sleep(0.6 * (attempt + 1))
    raise RuntimeError(str(last_error or "ASR API 请求失败。"))


def _transcribe_qwen_api(audio_path, chunks):
    from twobyteasr.llm_config import qwen_asr_endpoint_from_settings

    runtime_settings = _legacy_runtime_value("RUNTIME_SETTINGS", RUNTIME_SETTINGS)
    endpoint = qwen_asr_endpoint_from_settings(runtime_settings)
    context = build_qwen_asr_context(audio_path)
    workers = max(1, min(6, int(CLOUD_BATCH_WORKERS), len(chunks)))
    started = time.perf_counter()
    results = [None] * len(chunks)
    print(
        f"   使用 ASR API（{endpoint['model']}），{workers} 路并发转写短块..."
    )
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="qwen-asr-api")
    try:
        futures = {
            pool.submit(call_qwen_asr_api, item["audio"][0], context, endpoint=endpoint): index
            for index, item in enumerate(chunks)
        }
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
                index = futures[future]
                try:
                    text = future.result()
                except CancelledError:
                    raise
                except Exception as exc:
                    print(f"      [警告] Qwen API 短块 {index + 1}/{len(chunks)} 失败：{exc}")
                    continue
                if content_only(text):
                    results[index] = {
                        "start": chunks[index]["start"],
                        "end": chunks[index]["end"],
                        "text": text,
                    }
    except CancelledError:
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
    references = [item for item in results if item]
    if not references:
        raise RuntimeError("Qwen ASR API 没有成功返回任何短块。请检查 API Key、余额和网络。")
    print(
        f"   [完成] Qwen ASR API：{len(references)}/{len(chunks)} 个短块，"
        f"耗时 {time.perf_counter() - started:.1f} 秒。"
    )
    return references


def _run_firered_llm_worker(chunks):
    """Transcribe bounded ASR chunks in the isolated FireRed LLM environment."""
    import subtitle_core

    root = os.path.abspath(subtitle_core.SCRIPT_DIR)
    python_executable = os.path.join(
        root, ".venv-firered-llm", "Scripts", "python.exe"
    )
    worker = os.path.join(root, "firered_llm_worker.py")
    model_dir = os.path.join(root, "models", "FireRedASR2-LLM")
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
        with open(manifest_path, "w", encoding="utf-8") as stream:
            json.dump({"jobs": jobs}, stream, ensure_ascii=False)

        environment = os.environ.copy()
        environment["PYTHONUTF8"] = "1"
        environment["PYTHONIOENCODING"] = "utf-8"
        process = subprocess.Popen(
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
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            **hidden_subprocess_kwargs(),
        )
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
        if process.returncode != 0:
            raise RuntimeError(
                "FireRedASR2-LLM 子进程失败：" + "\n".join(output_lines[-20:])
            )
        with open(output_path, "r", encoding="utf-8") as stream:
            values = {
                int(item["segment_id"]): str(item.get("text") or "")
                for item in json.load(stream).get("results", [])
            }
        references = []
        for index, chunk in enumerate(chunks, 1):
            text = clean_subtitle_text(values.get(index, ""))
            if content_only(text):
                references.append(
                    {"start": chunk["start"], "end": chunk["end"], "text": text}
                )
        if not references:
            raise RuntimeError("FireRedASR2-LLM 没有生成可用文字。")
        return references


def transcribe_firered_llm_reference(audio_path, speech_regions, shared_audio=None):
    audio = shared_audio if shared_audio is not None else decode_audio_to_array(audio_path)
    chunks = build_qwen_asr_chunks(audio, speech_regions, AUDIO_SAMPLE_RATE)
    if not chunks:
        return []
    print(f"   加载 FireRedASR2-LLM，转写 {len(chunks)} 个人声短块...")
    references = _run_firered_llm_worker(chunks)
    print(f"   [完成] FireRedASR2-LLM：{len(references)}/{len(chunks)} 个短块。")
    return references


def transcribe_qwen_reference(
    audio_path,
    speech_regions,
    shared_audio=None,
    *,
    backend_override=None,
):
    """Qwen3-ASR 1.7B 提供第三份中文文字证据，不生成或修改时间戳。"""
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
    if backend == "whisper_turbo":
        try:
            return transcribe_whisper_reference(audio_path, speech_regions, shared_audio)
        except CancelledError:
            raise
        except Exception as exc:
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
        chunks = build_qwen_asr_chunks(audio, speech_regions, sampling_rate)
        if not chunks:
            print("   [警告] Qwen3-ASR 没有可转写的人声短块，本次跳过。")
            return []

        if backend == "api":
            return _transcribe_qwen_api(audio_path, chunks)
        if backend != "local":
            return []

        import gc
        import torch

        print(f"   加载 Qwen3-ASR 1.7B，按 VAD 短块生成第三份文字参考...")

        model = load_qwen_asr_model()
        if model is None:
            add_review_item(
                0.0,
                "Qwen3跳过",
                "Qwen3 复核未运行，本次仍使用 FireRed/MOSS",
                priority=1,
            )
            return []

        context = build_qwen_asr_context(audio_path)
        started = time.perf_counter()
        references = []
        batch_count = (len(chunks) + QWEN_ASR_BATCH_SIZE - 1) // QWEN_ASR_BATCH_SIZE
        for batch_index, offset in enumerate(
            range(0, len(chunks), QWEN_ASR_BATCH_SIZE), 1
        ):
            _raise_if_queue_cancelled()
            batch = chunks[offset : offset + QWEN_ASR_BATCH_SIZE]
            batch_started = time.perf_counter()
            results = model.transcribe(
                audio=[item["audio"] for item in batch],
                context=[context] * len(batch),
                language=["Chinese"] * len(batch),
                return_time_stamps=False,
            )
            for chunk, result in zip(batch, results):
                text = clean_subtitle_text(result.text)
                if content_only(text):
                    references.append(
                        {
                            "start": chunk["start"],
                            "end": chunk["end"],
                            "text": text,
                        }
                    )
            print(
                f"      Qwen3-ASR 批次 {batch_index}/{batch_count}："
                f"{time.perf_counter() - batch_started:.1f} 秒",
                flush=True,
            )
        elapsed = time.perf_counter() - started
        print(
            f"   [完成] Qwen3-ASR：{len(references)}/{len(chunks)} 个短块，"
            f"纯转写 {elapsed:.1f} 秒。"
        )
        return references
    except CancelledError:
        raise
    except Exception as exc:
        print(f"   [警告] Qwen3-ASR 复核失败，自动沿用 FireRed/MOSS：{exc}")
        add_review_item(
            0.0,
            "Qwen3失败",
            str(exc)[:160],
            priority=2,
        )
        return []
    finally:
        session_owned = model is not None and _qwen_model_is_session_owned(model)
        if model is not None and not session_owned:
            del model
        if owns_audio and audio is not None:
            del audio
        import gc

        gc.collect()
        if backend == "local":
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()


def write_pcm16_wav(path, audio):
    """从统一 float32 采样直接写 WAV，避免 ffmpeg 分段 seek 的时间取整。"""
    import numpy as np

    pcm = np.clip(np.asarray(audio), -1.0, 1.0)
    pcm = np.rint(pcm * 32767.0).astype("<i2", copy=False)
    with wave.open(path, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(AUDIO_SAMPLE_RATE)
        wav_file.writeframes(pcm.tobytes())


def transcribe_firered_reference(audio_source, audio_seconds, *, beam_size=3, force=False):
    """FireRed 提供第二份文字证据和可信边界，不直接覆盖主转写。"""
    use_firered = bool(
        _legacy_runtime_value(
            "USE_FIRERED_BOUNDARY_REFINEMENT", USE_FIRERED_BOUNDARY_REFINEMENT
        )
    )
    backend = str(_legacy_runtime_value("FIRERED_ASR_BACKEND", FIRERED_ASR_BACKEND))
    if (not use_firered or backend != "local") and not force:
        return []
    if not os.path.isdir(FIRERED_SOURCE_DIR) or not os.path.isdir(FIRERED_MODEL_DIR):
        print("   FireRed 边界模型未安装，本次仅做 60 fps 对齐。")
        return []
    print("   加载 FireRedASR2-AED，辅助校准字级首尾边界...")
    import gc
    import torch

    if not _cuda_runtime_ready():
        print("   [警告] FireRed 边界校准需要 CUDA，本次跳过。")
        return []

    if FIRERED_SOURCE_DIR not in sys.path:
        sys.path.insert(0, FIRERED_SOURCE_DIR)

    with _TORCH_PATCH_LOCK:
        # FireRedASR2-AED 在 bf16 下不稳定，强制 FP16；
        # 捕获与替换都在锁内，避免并发线程把已替换的 lambda 当成"原值"。
        original_bf16_check = torch.cuda.is_bf16_supported
        torch.cuda.is_bf16_supported = lambda: False
    model = None
    audio = None
    owns_audio = isinstance(audio_source, (str, bytes, os.PathLike))
    try:
        from twobyteasr.model_integrity import verify_model_files

        verify_model_files("firered_aed", FIRERED_MODEL_DIR)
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
        model = FireRedAsr2.from_pretrained("aed", FIRERED_MODEL_DIR, config)
        tokens = []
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
                write_pcm16_wav(chunk_path, audio[start_sample:end_sample])
                result = model.transcribe(
                    [f"chunk_{chunk_index:04d}"], [chunk_path]
                )[0]
                for token, start, end in result.get("timestamp") or []:
                    global_start = offset + float(start)
                    global_end = offset + float(end)
                    midpoint = (global_start + global_end) / 2.0
                    if owned_start <= midpoint < owned_end:
                        tokens.append(
                            {
                                "text": str(token),
                                "start": global_start,
                                "end": global_end,
                                "confidence": float(result.get("confidence", 0.75)),
                            }
                        )
                if is_last:
                    break
                offset += FIRERED_CHUNK_STEP_SECONDS

        print(f"   [完成] FireRed：{len(tokens)} 个候选字词边界。")
        return tokens
    except CancelledError:
        raise
    except Exception as exc:
        print(f"   [警告] FireRed-AED 识别失败：{exc}")
        return []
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
    chunks = []
    used = set()
    for region_start, region_end in regions:
        matches = []
        for index, token in enumerate(cleaned_tokens):
            midpoint = (token["start"] + token["end"]) / 2.0
            if region_start <= midpoint <= region_end:
                matches.append(token)
                used.add(index)
        if matches:
            chunks.append(
                {
                    "start": min(item["start"] for item in matches),
                    "end": max(item["end"] for item in matches),
                    "text": clean_subtitle_text("".join(item["text"] for item in matches)),
                    "source": source,
                    "tokens": matches,
                }
            )
    for index, token in enumerate(cleaned_tokens):
        if index not in used:
            chunks.append(
                {
                    "start": token["start"],
                    "end": token["end"],
                    "text": clean_subtitle_text(token["text"]),
                    "source": source,
                    "tokens": [token],
                }
            )
    return sorted(chunks, key=lambda item: (item["start"], item["end"]))


def transcribe_primary_reference(
    backend,
    audio_path,
    speech_regions,
    shared_audio,
    audio_seconds,
):
    """Run a non-MOSS primary backend and return normalized timed text chunks."""
    backend = str(backend or "moss")
    if backend == "firered":
        tokens = transcribe_firered_reference(
            shared_audio, audio_seconds, force=True
        )
        return tokens_to_reference_chunks(tokens, speech_regions, source="firered-primary")
    if backend == "firered_llm":
        return transcribe_firered_llm_reference(
            audio_path, speech_regions, shared_audio
        )
    if backend == "paraformer":
        tokens = transcribe_paraformer_timeline(shared_audio, force=True)
        return tokens_to_reference_chunks(tokens, speech_regions, source="paraformer-primary")
    mapped = "local" if backend == "qwen_local" else backend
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


# subtitle_core 通过 `from twobyteasr.asr import *` 使用本模块实现；
# 反向注册保证 legacy 端访问到的也是这里的版本，避免循环导入下的两份实现分叉。
import subtitle_core as _core
for _name in __all__:
    setattr(_core, _name, globals()[_name])
del _core, _name
