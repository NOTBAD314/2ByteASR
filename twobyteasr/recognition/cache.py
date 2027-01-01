"""cache stage implementation extracted from subtitle_core.

Recognition-side only (Studio caches live elsewhere): the per-stage result
cache and its signatures (``run_cached_stage``, ``cache_stage_signature``), the
run-event log that feeds progress to the UI (``record_run_event``), and the
shared 16 kHz audio (``load_shared_audio``).  A parameter that changes model
output must be part of the stage signature.
"""

import hashlib
import json
import io
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from pathlib import Path
import time
import uuid
from contextlib import ExitStack, contextmanager

from twobyteasr.recognition.pipeline_defaults import (
    AUDIO_SAMPLE_RATE, CACHE_SCHEMA_VERSION, CACHE_STAGE_VERSIONS, CONTENT_DOMAIN_HINT,
    FIRERED_CHUNK_SECONDS, FIRERED_CHUNK_STEP_SECONDS, GROUP_LOGIC_VERSION, MAX_SUBTITLE_CHARS,
    MAX_SUBTITLE_SECONDS, PIPELINE_BUILD_ID, POLISH_LOGIC_VERSION, PREFERRED_MAX_SUBTITLE_CHARS,
    QWEN_ASR_AUDIO_PAD_SECONDS, QWEN_ASR_CHUNK_SECONDS, QWEN_ASR_MAX_NEW_TOKENS, STARTUP_SELF_TEST_ID,
    TIMING_LOGIC_VERSION,
)
from twobyteasr.recognition.pipeline_environment import (
    CACHE_ROOT, FIRERED_ASR_BACKEND, FIRERED_MODEL_DIR, GAME_PROFILES_PATH, GLOSSARY_PATH,
    LEARNED_TERMS_PATH, QWEN_ASR_BATCH_SIZE, QWEN_ASR_MODEL, RUN_LOG_ROOT, USE_QWEN_ASR_REFERENCE,
)
from twobyteasr.recognition.review_items import capture_review_items, extend_review_items
from ..recognition.pipeline_compat import legacy_attribute as __getattr__, legacy_callback
from twobyteasr.recognition import reporting as task_reporting
from twobyteasr.system.processes import popen_hidden_subprocess, run_hidden_subprocess
from twobyteasr.recognition.run_context import get_runtime_context

enabled_game_lexicon_signature = legacy_callback("enabled_game_lexicon_signature")
runtime_content_profile_signature = legacy_callback("runtime_content_profile_signature")

RUN_EVENT_LOG_PATH = get_runtime_context().event_log_path
_EVENT_LOG_LOCK = threading.Lock()
_EVENT_LOG_SESSION_LEASE = None
_EVENT_LOG_SESSION_PATH = ""
_EVENT_LOG_SESSION_FILE = None
_EVENT_OBSERVER_LOCK = threading.RLock()
_EVENT_OBSERVERS = []
_VALIDATED_GROUP_PRODUCERS = frozenset({"ai", "mixed", "local_fast"})

__all__ = [
    'stable_digest',
    'file_digest',
    '_redact_runtime_secrets',
    'redact_runtime_secrets',
    'begin_run_event_log',
    'end_run_event_log',
    'record_run_event',
    'add_run_event_observer',
    'remove_run_event_observer',
    'run_event_observer',
    'media_cache_context',
    'decode_audio_to_array',
    'load_shared_audio',
    'cache_stage_signature',
    'atomic_write_json',
    'run_cached_stage',
    'api_stage_force_refresh',
    'run_cached_api_batch',
    'cached_stage_is_valid',
    'store_cached_stage_value',
    'cleanup_old_cache',
]

def stable_digest(value):
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def settled(question):
    """What a step was asked, without the moment its rows were compared.

    2026-12-25: ``caption_arbitration.arbitrate`` notes when it ran. Inside a key that moment made every new run
    of the same film a new question, and proofreading, punctuation and line breaks were paid for again.
    """
    def row(value):
        decision = value.get("caption_arbitration") if isinstance(value, dict) else None
        if not isinstance(decision, dict) or "timestamp" not in decision:
            return value
        return dict(value, caption_arbitration={key: item for key, item in decision.items() if key != "timestamp"})
    if not isinstance(question, dict):
        return question
    return {key: [row(item) for item in value] if isinstance(value, list) else value for key, value in question.items()}


def file_digest(path):
    try:
        with open(path, "rb") as file:
            return hashlib.sha256(file.read()).hexdigest()
    except OSError:
        return ""


def _runtime_secret_values():
    from subtitle_core import DASHSCOPE_API_KEY, HF_TOKEN, polish_llm_settings, group_llm_settings
    runtime_keys = []
    for resolver in (polish_llm_settings, group_llm_settings):
        try:
            runtime_keys.append(resolver().get("api_key", ""))
        except Exception:
            pass
    # Some legacy workers inject an override on the stage itself. Redact
    # both that value and the active facade's value, including after a switch.
    candidates = (DASHSCOPE_API_KEY, HF_TOKEN, globals().get("DASHSCOPE_API_KEY"),
                  globals().get("HF_TOKEN"), *runtime_keys)
    values = dict.fromkeys(value for value in candidates if isinstance(value, str) and value)
    return tuple(sorted(values, key=len, reverse=True))


# One event redacts every string in its payload. Resolving the secrets (two
# endpoint resolutions) per string made a large event cost ~20 ms, so an
# event resolves them once and nested redaction on this thread reuses them.
_SECRET_SCOPE = threading.local()


@contextmanager
def _resolved_runtime_secrets():
    previous = getattr(_SECRET_SCOPE, "values", None)
    if previous is None:
        _SECRET_SCOPE.values = _runtime_secret_values()
    try:
        yield
    finally:
        _SECRET_SCOPE.values = previous


def redact_runtime_secrets(value):
    text = str(value)
    secrets = getattr(_SECRET_SCOPE, "values", None)
    for secret in (_runtime_secret_values() if secrets is None else secrets):
        text = text.replace(secret, "<redacted>")
    return text


# 兼容旧调用；跨模块代码必须使用上面的公开名称，避免 ``import *``
# 按 Python 规则过滤下划线名称后在异常回退路径触发 NameError。
_redact_runtime_secrets = redact_runtime_secrets


def _redact_runtime_payload(value):
    """Redact secrets without flattening lists and dictionaries used by reports."""
    with _resolved_runtime_secrets():
        if isinstance(value, dict):
            return {
                str(key): _redact_runtime_payload(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [_redact_runtime_payload(item) for item in value]
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return redact_runtime_secrets(value)


def begin_run_event_log():
    """为本次队列建立内部 JSONL 日志，不在素材目录生成辅助文件。"""
    global RUN_EVENT_LOG_PATH, _EVENT_LOG_SESSION_LEASE, _EVENT_LOG_SESSION_PATH, _EVENT_LOG_SESSION_FILE
    end_run_event_log()
    runtime_context = get_runtime_context()
    log_root = RUN_LOG_ROOT
    try:
        os.makedirs(log_root, exist_ok=True)
    except OSError:
        log_root = os.path.join(tempfile.gettempdir(), "2ByteASR", "logs")
        try:
            os.makedirs(log_root, exist_ok=True)
        except OSError:
            RUN_EVENT_LOG_PATH = ""
            runtime_context.event_log_path = ""
            return "日志目录不可写，已继续运行（不影响字幕输出）"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    RUN_EVENT_LOG_PATH = os.path.join(
        log_root,
        f"auto_asr_{stamp}_{os.getpid()}_{uuid.uuid4().hex[:6]}.jsonl",
    )
    runtime_context.event_log_path = RUN_EVENT_LOG_PATH
    from ..storage.storage_service import register_cache, cache_lease
    register_cache(RUN_EVENT_LOG_PATH, 'log', producer='cache_run_event_log')
    try:
        lease = cache_lease(RUN_EVENT_LOG_PATH)
        lease.__enter__()
        try:
            handle = open(RUN_EVENT_LOG_PATH, "a", encoding="utf-8", buffering=1)
        except OSError:
            lease.__exit__(None, None, None)
            raise
        with _EVENT_LOG_LOCK:
            _EVENT_LOG_SESSION_LEASE = lease
            _EVENT_LOG_SESSION_PATH = RUN_EVENT_LOG_PATH
            _EVENT_LOG_SESSION_FILE = handle
    except OSError:
        pass
    record_run_event(
        "run_started",
        pid=os.getpid(),
        pipeline_build=PIPELINE_BUILD_ID,
        core_path=os.path.realpath(__file__),
        startup_self_test=STARTUP_SELF_TEST_ID,
    )
    return RUN_EVENT_LOG_PATH


def end_run_event_log():
    """Release the queue's diagnostic file after its final event, retaining its path."""
    global _EVENT_LOG_SESSION_LEASE, _EVENT_LOG_SESSION_PATH, _EVENT_LOG_SESSION_FILE
    with _EVENT_LOG_LOCK:
        lease, _EVENT_LOG_SESSION_LEASE = _EVENT_LOG_SESSION_LEASE, None
        _EVENT_LOG_SESSION_PATH = ""
        handle, _EVENT_LOG_SESSION_FILE = _EVENT_LOG_SESSION_FILE, None
    if handle is not None:
        try:
            handle.close()
        except OSError:
            pass
    if lease is not None:
        try:
            lease.__exit__(None, None, None)
        except OSError:
            pass


def _prune_run_event_logs(log_root, *, max_age_days=30, max_files=100):
    """Legacy no-op: registered logs follow storage's 14-day/200-MiB policy.

    Filename and age alone do not prove ownership. Maintenance is scheduled
    outside the recognition task and rechecks leases before every deletion.
    """


def add_run_event_observer(callback):
    """Subscribe to redacted structured runtime events."""
    if not callable(callback):
        raise TypeError("event observer must be callable")
    with _EVENT_OBSERVER_LOCK:
        if callback not in _EVENT_OBSERVERS:
            _EVENT_OBSERVERS.append(callback)
    return callback


def remove_run_event_observer(callback):
    with _EVENT_OBSERVER_LOCK:
        if callback in _EVENT_OBSERVERS:
            _EVENT_OBSERVERS.remove(callback)


@contextmanager
def run_event_observer(callback):
    add_run_event_observer(callback)
    try:
        yield callback
    finally:
        remove_run_event_observer(callback)


def record_run_event(event, **payload):
    with _resolved_runtime_secrets():
        _record_run_event(event, payload)


def _record_run_event(event, payload):
    payload.setdefault("monotonic_seconds", time.monotonic())
    context = get_runtime_context()
    from .pipeline_activity import current_phase
    phase=current_phase()
    if phase:payload.setdefault('phase',phase)
    if getattr(context,'shard_id',''):
        payload.setdefault('shard_id',context.shard_id)
        payload.setdefault('input_version',context.shard_input_version)
    if context.identity_task_active:
        payload.setdefault("job_id", context.job_id)
    from ..diagnostics.event_bridge import legacy_event
    legacy_event(str(event), payload, module="recognition", task_id=context.job_id if context.identity_task_active else None)
    safe_payload = {
        key: _redact_runtime_payload(value)
        for key, value in payload.items()
    }
    journal = getattr(context, 'task_journal', None)
    if journal is not None:
        # Required persistence is not a best-effort diagnostic observer.
        journal.event(str(event), safe_payload)
    task_reporting.record_media_event(event, **safe_payload)
    with _EVENT_OBSERVER_LOCK:
        observers = tuple(_EVENT_OBSERVERS)
    for observer in observers:
        try:
            observer(str(event), dict(safe_payload))
        except Exception:
            # Observability must never break subtitle generation.
            pass
    event_log_path = get_runtime_context().event_log_path or RUN_EVENT_LOG_PATH
    if not event_log_path:
        return
    row = {
        "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "event": str(event),
        **safe_payload,
    }
    line = redact_runtime_secrets(json.dumps(row, ensure_ascii=False)) + "\n"
    try:
        global _EVENT_LOG_SESSION_FILE
        with _EVENT_LOG_LOCK:
            if _EVENT_LOG_SESSION_LEASE is not None and event_log_path == _EVENT_LOG_SESSION_PATH:
                if _EVENT_LOG_SESSION_FILE is None or _EVENT_LOG_SESSION_FILE.closed:
                    _EVENT_LOG_SESSION_FILE = open(event_log_path, "a", encoding="utf-8", buffering=1)
                _EVENT_LOG_SESSION_FILE.write(line)
                session_owned = True
            else:
                session_owned = False
        if session_owned:
            from ..storage.storage_service import touch_cache
            touch_cache(event_log_path)
        else:
            with _EVENT_LOG_LOCK:
                from ..storage.storage_service import cache_lease, touch_cache
                with cache_lease(event_log_path):
                    with open(event_log_path, "a", encoding="utf-8") as file:
                        file.write(line)
                    touch_cache(event_log_path)
    except OSError:
        pass


def media_cache_context(media_path):
    from .recognition_result import media_identity_for_task
    context = get_runtime_context()
    identity = media_identity_for_task(media_path, context if context.identity_task_active else None)
    # A renamed or moved film goes on in the folder it already has (film_cache).
    from .film_cache import open_folder
    opened = open_folder(CACHE_ROOT, identity, Path(media_path).stem)
    cache_dir, identity, film = opened['cache_dir'], opened['identity'], opened['film']
    if film['continued_from']:
        print('   [缓存] 这部影片以前识别过，只是改了名字、位置或修改时间；接着用原来的结果，付过费的不重新付。')
        record_run_event('film_cache_continued', cache_dir=cache_dir, earlier_path=film['continued_from'],
                         path=film['identity']['path'])
    if getattr(context, 'task_journal', None) is not None:
        record_run_event('task_cache_prepared', cache_dir=cache_dir, identity=identity)
    from .audio_stream_choice import active_choice
    stream = active_choice(media_path, context) if context.identity_task_active else {}
    # The picked audio stream travels with its cache (2026-10-24); the
    # identity above already names it, so the directory is its own.
    return {"identity": identity, "cache_dir": cache_dir, "film": film, **({"audio_stream": stream} if stream else {})}


# ffmpeg 解码 watchdog（P1-6）：duration-aware absolute 上限。
# ffmpeg 以 -v error 运行，正常解码期间 stderr 无任何进度输出，无法用
# inactivity 检测；改用媒体时长推导上限（2x 实时余量 + 启动余量），
# 正常长素材（解码通常远快于 2x 实时）不会被误杀，异常卡死有界。
MIN_DECODE_TIMEOUT_SECONDS = 120.0
DECODE_TIMEOUT_REALTIME_FACTOR = 0.5
DECODE_TIMEOUT_STARTUP_MARGIN_SECONDS = 60.0
# 时长探测失败（ffprobe 不可用/解析失败）时的极宽松最终上限：仅防无限挂起。
FALLBACK_DECODE_TIMEOUT_SECONDS = 6 * 3600.0
DECODE_CANCEL_POLL_SECONDS = 0.1


def _probe_media_duration(media_path):
    """用 ffprobe 获取媒体时长（秒）；失败返回 None。"""
    probe = shutil.which("ffprobe")
    if not probe:
        return None
    try:
        completed = run_hidden_subprocess(
            [
                probe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                os.fspath(media_path),
            ],
            purpose="ffprobe shared audio duration",
            runner=subprocess.run,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=20,
        )
        value = float(completed.stdout.strip())
        return value if value > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _decode_stall_limit(duration_seconds):
    """duration-aware 解码上限；时长不可用时回退极宽松最终上限。"""
    if not duration_seconds or duration_seconds <= 0:
        return FALLBACK_DECODE_TIMEOUT_SECONDS
    return max(
        MIN_DECODE_TIMEOUT_SECONDS,
        duration_seconds * DECODE_TIMEOUT_REALTIME_FACTOR
        + DECODE_TIMEOUT_STARTUP_MARGIN_SECONDS,
    )


def decode_audio_to_array(media_path, cancellation_token=None, _stall_limit=None, *, audio_stream=None):
    """用 ffmpeg 解码为统一 16k 单声道 float32。

    - 用户取消：终止 ffmpeg 进程树后抛项目统一 ``CancelledError``；
    - 异常卡死（duration-aware stall limit）：终止进程树后抛明确
      ``RuntimeError``；
    - ``cancellation_token`` 为 None 表示调用者主动选择不可取消。
    - ``audio_stream``（``audio_stream_choice``，2026-10-24）：只解码首页选的
      那条音轨（``-map 0:a:N``），并按它相对第一条音轨的起点补齐/裁掉开头；
      None 时命令与之前相同（FFmpeg 自选音轨）。
    """
    import numpy as np

    from twobyteasr.system.processes import stop_process_tree
    from twobyteasr.recognition.service import CancelledError
    from .audio_stream_choice import align_samples, ffmpeg_map

    command = [
        "ffmpeg",
        "-v",
        "error",
        "-i",
        os.fspath(media_path),
        *ffmpeg_map(audio_stream),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(AUDIO_SAMPLE_RATE),
        "-f",
        "f32le",
        "pipe:1",
    ]
    stall_limit = (
        _stall_limit
        if _stall_limit is not None
        else _decode_stall_limit(_probe_media_duration(media_path))
    )
    process = popen_hidden_subprocess(
        command,
        purpose="ffmpeg shared audio decode",
        process_factory=subprocess.Popen,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    started = time.monotonic()
    # communicate(timeout) 轮询循环：每次调用都会 drain 已到达的
    # stdout/stderr（PCM 可能数 GB），不会产生 PIPE deadlock；
    # TimeoutExpired 只是"尚未结束"，可再次调用继续读取。
    while True:
        try:
            stdout, stderr = process.communicate(timeout=DECODE_CANCEL_POLL_SECONDS)
            break
        except subprocess.TimeoutExpired as exc:
            if cancellation_token is not None and cancellation_token.is_cancelled:
                stop_process_tree(process)
                raise CancelledError("任务已取消。") from None
            if time.monotonic() - started > stall_limit:
                detail = (
                    (exc.stderr or b"").decode("utf-8", errors="replace")[-1200:]
                )
                stop_process_tree(process)
                raise RuntimeError(
                    f"音频解码长时间无响应（超过 {stall_limit:.0f} 秒），"
                    f"ffmpeg 已被终止：{os.path.basename(os.fspath(media_path))}。"
                    f"{detail}"
                ) from None
    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace")[-1200:]
        raise RuntimeError(f"ffmpeg 音频解码失败：{detail}")
    audio = np.frombuffer(stdout, dtype="<f4")
    if audio.ndim != 1 or audio.size == 0:
        raise RuntimeError("统一音频解码没有得到有效的单声道采样。")
    return align_samples(audio, audio_stream, AUDIO_SAMPLE_RATE)


def _read_shared_audio_memmap(audio_path, meta_path):
    """Keep the immutable NPY and its identity sidecar leased through array views."""
    import numpy as np
    import weakref
    from ..storage.storage_service import cache_lease
    leases = ExitStack()
    try:
        leases.enter_context(cache_lease(audio_path))
        leases.enter_context(cache_lease(meta_path))
        audio = np.load(audio_path, mmap_mode='r', allow_pickle=False)
        if not isinstance(audio, np.memmap):
            close = getattr(audio, 'close', None)
            if callable(close):close()
            raise ValueError('Shared audio cache must be a memory-mapped NPY')
        audio._storage_lease_finalizer = weakref.finalize(audio, leases.close)
        return audio
    except Exception:
        leases.close()
        raise


def load_shared_audio(media_path, cache_context):
    """读取隐藏的 float32 PCM 缓存；缓存损坏时自动重新解码。"""
    import numpy as np

    audio_path = os.path.join(cache_context["cache_dir"], "audio_16k.npy")
    meta_path = os.path.join(cache_context["cache_dir"], "audio_meta.json")
    from ..storage.storage_service import register_cache, cache_lease
    with ExitStack() as leases:
        for path in (audio_path, meta_path, audio_path+'.tmp', meta_path+'.tmp'):
            leases.enter_context(cache_lease(path))
        signature = cache_stage_signature("audio")
        cache_reject_reason = "missing_artifact"
        try:
            with open(meta_path, "r", encoding="utf-8") as file:
                meta = json.load(file)
            if (
                meta.get("schema") == CACHE_SCHEMA_VERSION
                and meta.get("identity") == cache_context["identity"]
                and meta.get("signature") == signature
                and int(meta.get("sample_rate", 0)) == AUDIO_SAMPLE_RATE
                and os.path.isfile(audio_path)
            ):
                audio = _read_shared_audio_memmap(audio_path, meta_path)
                if audio.ndim == 1 and audio.size == int(meta.get("samples", -1)):
                    print(
                        f"   [缓存命中] 统一音频，{audio.size / AUDIO_SAMPLE_RATE:.2f} 秒。"
                    )
                    try:
                        os.utime(cache_context["cache_dir"], None)
                    except OSError:
                        pass
                    record_run_event("cache_hit", stage="audio", path=audio_path)
                    record_run_event("CACHE_ACCEPTED", stage="audio", path=audio_path, reason="fingerprint_match,model_hash_match,upstream_hash_match,schema_match")
                    for path in (audio_path, meta_path):
                        register_cache(path, 'audio', source=str(media_path), producer='cache_shared_audio')
                    return audio
                audio._mmap.close()
                audio._storage_lease_finalizer()
                del audio
        except (OSError, ValueError, TypeError):
            cache_reject_reason = "invalid_artifact"
        record_run_event("CACHE_REJECTED", stage="audio", path=audio_path, reason=cache_reject_reason)

        decoded = decode_audio_to_array(
            media_path,
            cancellation_token=get_runtime_context().cancellation_token,
            audio_stream=cache_context.get("audio_stream") or None,
        )
        temp_audio_path = audio_path + ".tmp"
        try:
            with open(temp_audio_path,'wb') as stream:
                np.save(stream, decoded, allow_pickle=False)
            os.replace(temp_audio_path, audio_path)
            atomic_write_json(
                meta_path,
                {
                    "schema": CACHE_SCHEMA_VERSION,
                    "created_at": time.time(),
                    "identity": cache_context["identity"],
                    "signature": signature,
                    "sample_rate": AUDIO_SAMPLE_RATE,
                    "samples": int(decoded.size),
                    "dependency_hash": stable_digest(cache_context["identity"]),
                },
            )
        finally:
            if os.path.exists(temp_audio_path):
                try:
                    os.remove(temp_audio_path)
                except OSError:
                    pass
        duration = decoded.size / AUDIO_SAMPLE_RATE
        del decoded
        audio = _read_shared_audio_memmap(audio_path, meta_path)
        for path in (audio_path, meta_path):
            register_cache(path, 'audio', source=str(media_path), producer='cache_shared_audio')
        record_run_event("cache_write", stage="audio", path=audio_path)
        print(f"   [缓存写入] 统一音频，{duration:.2f} 秒。")
        return audio


def _background_identity():
    """What the proofreader is told about the film besides its rows; empty when there is nothing.

    2026-12-25: the moment inside every row (see ``settled``) used to make each run a new question and hid that the
    user's background notes and the installed official dictionaries were missing here.
    """
    from ..glossary import knowledge_base, official_dictionary
    notes = knowledge_base.block_identity(knowledge_base.background_block())
    try:
        names = official_dictionary.identity(official_dictionary.active(official_dictionary._context_games()))
    except (sqlite3.Error, OSError, official_dictionary.DictionaryError):
        names = ""
    return {**({"background_notes": notes} if notes else {}), **({"official_dictionaries": names} if names else {})}


def cache_stage_signature(stage, extra=None, provider_snapshot=None, *, whole_film=False):
    runtime_context = get_runtime_context()
    version = CACHE_STAGE_VERSIONS.get(stage)
    if stage=='diarizen_v2':version=1
    if version is None and str(stage).startswith("primary_"):
        version = CACHE_STAGE_VERSIONS["primary_backend"]
    if version is None:
        raise ValueError(f"未登记缓存阶段：{stage}")
    base = {
        "schema": CACHE_SCHEMA_VERSION,
        "stage": stage,
        "version": version,
    }
    from .language_guard import settings_policy
    guard = settings_policy(runtime_context.asr_settings_snapshot, runtime_context.requested_language)
    models = (runtime_context.asr_settings_snapshot or {}).get('models', {})
    if stage == 'primary_haas_ja' or (stage == 'qwen' and models.get('qwen_asr_backend') == 'haas_ja'):
        from .haas_backend import RUNTIME_VERSION, configuration
        config = configuration(runtime_context.asr_settings_snapshot)
        base['haas'] = dict(engine=RUNTIME_VERSION, quantization=config.quantization, device=config.device)
    if str(stage) in {'primary_cohere_transcribe', 'primary_cohere_transcribe_nano'}:
        from . import cohere_backend, cohere_units
        base['cohere'] = dict(protocol=cohere_backend.PROTOCOL, units=cohere_units.UNIT_POLICY,
                              window_seconds=cohere_backend.WINDOW_SECONDS)
    if guard['language'] != 'auto':
        language_identity = {'language': guard['language'], 'strict': guard['strict'],
                             'requested_locale': runtime_context.requested_language,
                             'speaker_source': runtime_context.speaker_source}
        if str(stage).startswith('primary_') or stage in {'moss', 'qwen'}:
            from ..providers.asr_language_control import VERSION as request_policy_version
            base['source_language_request'] = {**language_identity, 'contract': request_policy_version}
        elif stage in {'firered_primary', 'firered_llm', 'polished', 'grouped', 'grouped_local', 'final_timing'}:
            base['derived_language_policy'] = {**language_identity, 'contract': guard['version']}
    if stage in {'firered', 'grouped', 'grouped_local', 'final_timing'}:
        from .alignment_backend import cache_identity
        base['forced_alignment_identity'] = cache_identity(runtime_context.asr_settings_snapshot)
    policy = (runtime_context.recognition_snapshot or {}).get('language_recovery_policy') or {}
    if str(stage).startswith('primary_'):
        if policy.get('force_cloud'):
            base['explicit_cloud_generation'] = runtime_context.job_id
        if policy.get('reuse_candidates'):
            base['saved_candidate_reprocess'] = stable_digest(policy)
            base['reprocess_language'] = runtime_context.requested_language
    if stage == 'firered':
        base['firered_adapter_contract'] = 'transcribed-word-admission-v2'
    if stage in {'qwen', 'primary_qwen_local'}:
        from ..subtitle_rules.language_rules import qwen_language_name
        actual_language = runtime_context.task_language or runtime_context.requested_language
        base['request_language'] = qwen_language_name(actual_language)
        base['prompt_echo'] = 1  # 2026-12-25: answers kept before this may hold the prompt itself
        policy = (runtime_context.recognition_snapshot or {}).get('language_recovery_policy') or {}
        if policy.get('explicit_local_range'):
            base['local_range_contract'] = 'local-language-range-v4-checked-window-receipts'
    if stage in {'grouped','grouped_local','final_timing'}:
        from ..subtitle_rules.grouping_quality import QUALITY_VERSION
        base['grouping_quality_version'] = QUALITY_VERSION
        from ..subtitle_rules.segmentation_profiles import task_language_tag, profile_for, VERSION, SPAN_VERSION
        tag=task_language_tag();profile=profile_for(tag)
        base['segmentation_language_policy']={'language':tag,'version':VERSION,'rules':profile.fingerprint,
                                              'spans':SPAN_VERSION,'unit':profile.unit}
        if stage=='grouped':
            from ..subtitle_rules.grouping_request import grouping_prompt_key
            base['effective_grouping_prompt']=grouping_prompt_key(tag)
    if stage in {'pause_marks', 'grouped_local'}:
        # The line length the user asked for; the AI line breaking has it in its prompt key.
        from ..subtitle_rules.segmentation_profiles import current_profile, profile_for, task_language_tag
        own = current_profile()
        if own != profile_for(task_language_tag()):
            base['line_length'] = [own.hard_max, own.intact_max]
    if stage == 'primary_api' or stage in {'firered_primary', 'polished', 'grouped', 'grouped_local', 'final_timing'}:
        from .transcript_fidelity import RULE_VERSION
        base['transcript_fidelity'] = RULE_VERSION
    # Version ALL derived identities, including child batches. Independent audio,
    # VAD, FireRed and Qwen evidence keep their existing signatures.
    if stage in {"firered_primary", "firered_llm", "polished", "grouped", "grouped_local", "final_timing"}:
        base["firered_admission"] = "transcribed-word-admission-v2"
        base["primary_context_contract"] = "moss-full-context-v1"
        base["local_review_contract"] = "qwen-worker-shared-float32-v1-particle-safe-v1"
        # Japanese tasks use different text rules and timing evidence. Chinese
        # signatures stay byte-identical so existing caches remain valid.
        if str(getattr(runtime_context, "task_language", "") or "") == "ja":
            base["task_language"] = "ja"
            base["japanese_rules"] = "ja-text-v2-bunsetsu"
        elif str(getattr(runtime_context, "task_language", "") or "") not in {"", "zh"}:
            # English and European text/timing policies differ too. Keep the
            # language-independent audio and raw auto-ASR caches reusable.
            base["task_language"] = str(runtime_context.task_language)
    if stage == "audio":
        base.update({"sample_rate": AUDIO_SAMPLE_RATE, "format": "float32-mono"})
    elif stage == "qwen":
        base.update(
            {
                "model": QWEN_ASR_MODEL,
                "worker_contract": "qwen-worker-shared-float32-v1",
                "generation_policy": "measured-stop-duration-scaled-with-bounded-window-recovery",
                "reference_projection": "temporal-ordered-local-span-v1",
                "max_new_tokens": QWEN_ASR_MAX_NEW_TOKENS,
                "chunk": QWEN_ASR_CHUNK_SECONDS,
                "pad": QWEN_ASR_AUDIO_PAD_SECONDS,
                "batch_size": QWEN_ASR_BATCH_SIZE,
                "domain": CONTENT_DOMAIN_HINT,
                # 开关必须进签名：否则关闭开关后旧缓存仍会被命中并复用 Qwen 证据。
                "enabled": bool(USE_QWEN_ASR_REFERENCE),
            }
        )
    elif stage == "firered":
        from .firered_checkpoints import VERSION as FIRERED_EVIDENCE_VERSION
        base.update(
            {
                **({'evidence_contract':FIRERED_EVIDENCE_VERSION} if FIRERED_ASR_BACKEND=='local' else {}),
                "chunk": FIRERED_CHUNK_SECONDS,
                "step": FIRERED_CHUNK_STEP_SECONDS,
                "model_mtime": (
                    os.path.getmtime(os.path.join(FIRERED_MODEL_DIR, "model.pth.tar"))
                    if os.path.isfile(os.path.join(FIRERED_MODEL_DIR, "model.pth.tar"))
                    else 0
                ),
            }
        )
    elif stage == "polished":
        from ..subtitle_rules.correction_risk import RULE_VERSION as CORRECTION_RISK_VERSION
        base.update(content_language=str(getattr(runtime_context, 'task_language', '') or
                                        getattr(runtime_context, 'requested_language', '') or 'auto'),
                    correction_risk=CORRECTION_RISK_VERSION)
        from ..providers.asr_provider_snapshot import task_provider_snapshot, POLISH_PROMPT_VERSION
        from ..glossary.terminology import runtime_snapshot
        from ..glossary.terminology_retrieval import RULE_VERSION as TERM_RETRIEVAL_VERSION
        from ..subtitle_rules.number_fidelity import RULE_VERSION as NUMBER_RULE_VERSION, preference
        snapshot = provider_snapshot or task_provider_snapshot('polish')
        endpoint = snapshot.endpoint()
        vocabulary_snapshot = runtime_snapshot()
        frozen_vocabulary = getattr(runtime_context, 'glossary_snapshot', None) is not None
        base['provider_snapshot'] = snapshot.cache_identity()
        from ..glossary.source_review_policy import VERSION as review_policy
        from .polish_input_windows import MAX_SECONDS, MAX_CHARACTERS
        base.update(polish_input_limits=(MAX_SECONDS, MAX_CHARACTERS),
            review_policy=review_policy, glossary_snapshot_digest=vocabulary_snapshot.digest,
            terminology_retrieval_rules=TERM_RETRIEVAL_VERSION, correction_protocol=POLISH_PROMPT_VERSION,
            number_rules=NUMBER_RULE_VERSION, prefer_arabic_numbers=preference())
        from ..subtitle_rules import proofread_scope
        if proofread_scope.doubtful_only() and not whole_film:  # the whole-film result keeps the key it always had
            base['proofread_scope'] = proofread_scope.RULE_VERSION
        base.update(
            {
                "provider": endpoint["provider"],
                "model": endpoint["model"],
                "base_url": endpoint["base_url"],
                "domain": CONTENT_DOMAIN_HINT,
                "glossary": file_digest(GLOSSARY_PATH),
                "game_profiles": (vocabulary_snapshot.digest if frozen_vocabulary
                                  else file_digest(GAME_PROFILES_PATH)),
                "game_lexicons": (
                    {library.id: library.revision for library in vocabulary_snapshot.libraries}
                    if frozen_vocabulary else enabled_game_lexicon_signature()
                    if runtime_context.enable_domain_terms
                    else {}
                ),
                "logic": POLISH_LOGIC_VERSION,
                "runtime_profile": runtime_content_profile_signature(),
                **_background_identity(),
                "verified_terms": (
                    vocabulary_snapshot.digest if frozen_vocabulary else file_digest(GAME_PROFILES_PATH)
                    if runtime_context.enable_domain_terms
                    else ""
                ),
                "learned_terms": (
                    vocabulary_snapshot.digest if frozen_vocabulary else file_digest(LEARNED_TERMS_PATH)
                    if runtime_context.enable_domain_terms
                    else ""
                ),
            }
        )
    elif stage == "grouped_local":
        from ..subtitle_rules.grouping_contract import CONTRACT_VERSION
        from ..subtitle_rules.grouping_quality import CLOCK_RULE
        base["source_contract_version"] = CONTRACT_VERSION
        base["clock_rule"] = CLOCK_RULE
        base.update(max_chars=MAX_SUBTITLE_CHARS, preferred_chars=PREFERRED_MAX_SUBTITLE_CHARS,
                    max_seconds=MAX_SUBTITLE_SECONDS, logic=GROUP_LOGIC_VERSION,
                    runtime_profile=runtime_content_profile_signature())
    elif stage == "grouped":
        from ..providers.asr_provider_snapshot import task_provider_snapshot, GROUP_CACHE_VERSION
        from ..subtitle_rules.grouping_editor import PROMPT_VERSION, enabled as editor_enabled
        snapshot = provider_snapshot or task_provider_snapshot("group")
        endpoint = snapshot.endpoint()
        base.update(
            {
                "provider_snapshot": snapshot.cache_identity(),
                "cache_version": GROUP_CACHE_VERSION,
                "provider": endpoint["provider"],
                "model": endpoint["model"],
                "base_url": endpoint["base_url"],
                "max_chars": MAX_SUBTITLE_CHARS,
                "preferred_chars": PREFERRED_MAX_SUBTITLE_CHARS,
                "max_seconds": MAX_SUBTITLE_SECONDS,
                "logic": GROUP_LOGIC_VERSION,
                "runtime_profile": runtime_content_profile_signature(),
            }
        )
        if editor_enabled(runtime_context):
            base["grouping_editor"] = PROMPT_VERSION
    elif stage == "firered_primary":
        # 主播人数直接决定哪些 MOSS 标签进入成片。必须进入缓存签名，
        # 否则同一素材先按两人运行后再改成三人仍会命中旧的两人主稿。
        # This is the uncorrected ASR/speaker assembly. Its producer never
        # reads terminology or number preferences; changes to those affect
        # downstream correction only and must reuse the same ASR evidence.
        base.update({"speaker_selection": {
            "expected_speakers": int(runtime_context.expected_speakers),
            "dialogue_coverage_mode": str(runtime_context.dialogue_coverage_mode),
        }})
    elif stage == "final_timing":
        from ..subtitle_rules.number_fidelity import RULE_VERSION, preference
        from ..providers.asr_provider_snapshot import GROUP_CACHE_VERSION
        base.update({"logic": TIMING_LOGIC_VERSION, 'fidelity_rules': RULE_VERSION,
                     'prefer_arabic_numbers': preference(), 'cohesion_rules': 2,
                     'grouping_boundary_contract': GROUP_CACHE_VERSION})
    elif stage == "firered_llm":
        base.update({"logic": file_digest(__file__)})
    if extra is not None:
        base["dependency"] = stable_digest(settled(extra))
    from ..glossary.adaptive_delivery import input_signature
    personalized = input_signature(stage, runtime_context, extra)
    if personalized:
        base["adaptive_input"] = personalized
    return stable_digest(base)


def atomic_write_json(path, payload):
    from ..storage.atomic_files import write_text_atomic
    # Flush the artifact before cache_write publishes its checkpoint. Unique
    # temporary names also avoid cross-task clobbering of an incomplete file.
    write_text_atomic(path, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def _prompt_family(extra):
    # Same audio, adapter, language and VAD, regardless of the glossary.
    plain = {key: value for key, value in extra.items() if key != 'prompt_hotwords'}
    return cache_stage_signature('primary_api', plain)


def _confirm_changed_prompt(stage, cache_context, extra, owner):
    if stage != 'primary_api' or not isinstance(extra, dict):
        return
    if not extra.get('prompt_hotwords') and extra.get('api_protocol') not in {
            'dashscope_multimodal', 'openai_transcription', 'azure_transcription', 'openai_chat'}:
        return
    policy = (owner.recognition_snapshot or {}).get('language_recovery_policy') or {}
    if policy.get('force_cloud') or policy.get('reuse_candidates'):
        return
    if (owner.asr_settings_snapshot or {}).get('models', {}).get('cloud_resubmit_confirmed') is True:
        return
    # Old primary_api.json files do not tell us which terms were used. Never
    # assume a match or charge for a replacement without the existing retry dialog.
    root = Path(cache_context['cache_dir'])
    family = _prompt_family(extra)
    if not any(root.glob(f'primary_api-hints-{family[:16]}-*.json')):
        if not extra.get('prompt_hotwords'):
            return
        try:
            old = json.loads((root / 'primary_api.json').read_text('utf-8'))
        except (OSError, ValueError):
            return
        if not isinstance(old, dict) or old.get('identity') != cache_context['identity'] or old.get('signature') != family:
            return
    from ..providers.cloud_api_worker import ERROR_MARKER, RESUBMIT_ACTION
    message = '已有云端识别稿，但无法确认与当前热词一致。已保留原稿，未重新上传。'
    problem = dict(category='resubmit_needed', code='hotwords_changed', message=message,
                   action=RESUBMIT_ACTION, link='', resubmit=True)
    error = RuntimeError(message + RESUBMIT_ACTION + '\n' + ERROR_MARKER + json.dumps(problem, ensure_ascii=False))
    error.problem = problem
    raise error


def _stage_cache_path(stage, cache_context, signature, extra=None):
    # Legacy grouped.json is retained verbatim. New identities never replace it.
    policy = (get_runtime_context().recognition_snapshot or {}).get('language_recovery_policy') or {}
    if str(stage).startswith('primary_') and (policy.get('force_cloud') or policy.get('reuse_candidates')):
        return os.path.join(cache_context['cache_dir'], f'{stage}-{signature}.json')
    if stage == 'primary_api' and isinstance(extra, dict) and extra.get('prompt_hotwords'):
        return os.path.join(cache_context['cache_dir'], f'primary_api-hints-{_prompt_family(extra)[:16]}-{signature}.json')
    name = (f"moss-full-context-{signature}.json" if stage == "moss" else
            f"grouped-snapshot-{signature}.json" if stage == "grouped" else f"{stage}.json")
    return os.path.join(cache_context["cache_dir"], name)


def _grouped_stage_text_valid(value, extra_signature):
    source = extra_signature.get("segments") if isinstance(extra_signature, dict) else None
    if source is None:
        return False
    from ..subtitle_rules.grouping_contract import grouped_result_is_valid
    return grouped_result_is_valid(source, value)


# Plain words for the user when a grouping result is refused (2026-10-21: the bare
# "did not pass" message gave the user nothing to act on).
_GROUPING_PROBLEMS = {
    "source_time_mismatch": "有字幕的时间超出了它那句话本身的起止",
    "text_mutation_rejected": "字幕文字和识别原文对不上",
    "protected_boundary": "有一条字幕跨过了不同说话人或相隔较远的两句",
    "invalid_time": "有字幕的时间无效",
    "source_identity": "说话人或句子编号对不上",
    "source_text": "有字幕的文字为空",
}


def _grouped_stage_problem(value, extra_signature):
    """Why a grouping result fails the source contract, in plain words ('' when it passes)."""
    source = extra_signature.get("segments") if isinstance(extra_signature, dict) else None
    if source is None:
        return "缺少断句来源"
    from ..subtitle_rules.grouping_contract import GroupingContractError, validate_grouping_result
    try:
        validate_grouping_result(source, value)
    except GroupingContractError as error:
        return _GROUPING_PROBLEMS.get(error.category, str(error))
    except (TypeError, AttributeError, KeyError) as error:
        return f"结果格式错误（{type(error).__name__}）"
    return ""


def run_cached_stage(
    stage,
    cache_context,
    runner,
    encoder=lambda value: value,
    decoder=lambda value: value,
    extra_signature=None,
    should_cache=lambda value: True,
):
    owner=get_runtime_context()
    from ..subtitle_rules.grouping_contract import runtime_task_binding
    task_binding = runtime_task_binding(owner)
    def require_current():
        from .run_context import context_is_current
        if (get_runtime_context() is not owner or not context_is_current(owner) or bool(getattr(owner.cancellation_token,'is_cancelled',False))
                or stage in {"grouped", "grouped_local"} and runtime_task_binding(owner) != task_binding):
            from .service import CancelledError
            raise CancelledError('阶段缓存任务已取消，拒绝迟到结果。')
    require_current()
    signature = cache_stage_signature(stage, extra_signature)
    accepted = {signature}
    if stage == 'polished':
        # The whole film proofread answers for its doubtful lines too: asking for less must not cost more.
        accepted.add(cache_stage_signature(stage, extra_signature, whole_film=True))
    cache_path = _stage_cache_path(stage, cache_context, signature, extra_signature)
    dependency_hash = stable_digest(settled(extra_signature)) if extra_signature is not None else ""
    rejected_reason = "missing_artifact"
    try:
        with open(cache_path, "r", encoding="utf-8") as file:
            payload = json.load(file)
        reasons = []
        if payload.get("schema") != CACHE_SCHEMA_VERSION:
            reasons.append("schema_mismatch")
        if payload.get("identity") != cache_context["identity"]:
            reasons.append("fingerprint_mismatch")
        if payload.get("signature") not in accepted:
            reasons.append("model_hash_or_settings_mismatch")
        if dependency_hash and payload.get("dependency_hash") != dependency_hash:
            reasons.append("upstream_hash_mismatch" if payload.get("dependency_hash") else "missing_dependency")
        if api_stage_force_refresh(stage):
            reasons.append("force_refresh")
        if stage == 'firered' and FIRERED_ASR_BACKEND=='local':
            from .firered_checkpoints import reusable_result
            if not reusable_result(payload.get('data')):
                reasons.append('untrusted_alignment_evidence')
        if stage == "grouped" and (payload.get("producer") not in _VALIDATED_GROUP_PRODUCERS or payload.get("validation") != "source_contract_v1"):
            reasons.append("legacy_or_unvalidated_grouped")
        if not reasons:
            require_current()
            decoded = decoder(payload.get("data"))
            if stage in {"grouped", "grouped_local"} and not _grouped_stage_text_valid(decoded, extra_signature):
                reasons.append("text_mismatch")
        if not reasons:
            if stage == "grouped" and isinstance(extra_signature, dict):
                from ..subtitle_rules.grouping import recheck_grouped_clocks
                recheck_grouped_clocks(decoded, extra_signature.get("segments", ()),
                    extra_signature.get("firered_tokens", ()), extra_signature.get("speech_regions", ()))
            require_current()
            if stage=='polished':
                owner.polishing_summary=dict(payload.get('polishing_summary') or {})
                # Legacy nested search state does not prove a search ran in
                # this task; the independent search executor owns its receipt.
                owner.polishing_summary.pop('terminology', None)
                if owner.polishing_summary:
                    owner.polishing_summary['cached']=True
                    record_run_event('polishing_summary',**owner.polishing_summary)
            extend_review_items(payload.get("review_items", []))
            try:
                os.utime(cache_context["cache_dir"], None)
            except OSError:
                pass
            print(f"   [缓存命中] {stage}，跳过重复计算。")
            record_run_event("CACHE_ACCEPTED", stage=stage, path=cache_path, reason="fingerprint_match,model_hash_match,upstream_hash_match,schema_match")
            record_run_event("cache_hit", stage=stage, path=cache_path)
            if stage in {"grouped", "grouped_local"}:
                from ..providers.asr_provider_snapshot import GroupedBatchResult
                return GroupedBatchResult(decoded, origin=payload.get("producer", "local"),
                    validated=stage == "grouped" or payload.get("producer") == "local_fast",
                    cache_hit=True, data_validated=True, result_status=payload.get("result_status"))
            return decoded
        rejected_reason = ",".join(reasons) or rejected_reason
        record_run_event("CACHE_REJECTED", stage=stage, path=cache_path, reason=rejected_reason)
    except (OSError, ValueError, TypeError):
        record_run_event("CACHE_REJECTED", stage=stage, path=cache_path, reason=rejected_reason)

    _confirm_changed_prompt(stage, cache_context, extra_signature, owner)
    with capture_review_items() as stage_review_items:
        value = runner()
    require_current()
    problem = _grouped_stage_problem(value, extra_signature) if stage in {"grouped", "grouped_local"} else ""
    if problem:
        record_run_event("grouping_result_refused", stage=stage, problem=problem)
        raise ValueError(f"断句阶段结果未通过来源正文、归属与时间校验：{problem}；未提交或缓存。"
                         "请重新识别；同一个视频反复出现时，请用“回报问题”把这次的运行日志发给开发者。")
    extend_review_items(stage_review_items)
    used_fallback = any(
        item.get("category") in ("漏句回退", "校对回退", "断句回退")
        for item in stage_review_items
    )
    if stage == 'polished' and int((getattr(owner, 'polishing_summary', {}) or {}).get('fallback_cues', 0) or 0):
        used_fallback = True
    verified_group = stage != "grouped" or (
        getattr(value, "origin", None) in _VALIDATED_GROUP_PRODUCERS and getattr(value, "validated", False)
        and _grouped_stage_text_valid(value, extra_signature))
    verified_alignment = True
    if stage == 'firered' and FIRERED_ASR_BACKEND=='local':
        from .firered_checkpoints import reusable_result
        verified_alignment = reusable_result(value)
        if not verified_alignment:
            record_run_event('cache_not_written',stage=stage,reason='untrusted_alignment_evidence')
    if should_cache(value) and not used_fallback and verified_group and verified_alignment:
        atomic_write_json(
            cache_path,
            {
                "schema": CACHE_SCHEMA_VERSION,
                "created_at": time.time(),
                "identity": cache_context["identity"],
                "signature": signature,
                "dependency_hash": dependency_hash,
                **({"producer": getattr(value, "origin", "local"), "result_status":getattr(value,"result_status",None), "validation": "source_contract_v1"}
                    if stage in {"grouped", "grouped_local"} else {}),
                "model_identity": (extra_signature.get("model_identity") if isinstance(extra_signature, dict) else ""),
                "runtime_version": (extra_signature.get("runtime_version") if isinstance(extra_signature, dict) else "") or PIPELINE_BUILD_ID,
                "upstream_artifact_hashes": (extra_signature.get("upstream_artifact_hashes") if isinstance(extra_signature, dict) else {}),
                "review_items": stage_review_items,
                **({'polishing_summary': {key: item for key, item in
                    (getattr(owner, 'polishing_summary', {}) or {}).items()
                    if key != 'terminology'}} if stage == 'polished' else {}),
                "data": encoder(value),
            },
        )
        print(f"   [缓存写入] {stage}")
        record_run_event("cache_write", stage=stage, path=cache_path)
    elif used_fallback:
        print(f"   [缓存跳过] {stage} 使用了回退结果，下次仍会重试。")
        record_run_event("cache_skip_fallback", stage=stage)
    if stage in {"grouped", "grouped_local"}:
        from ..providers.asr_provider_snapshot import GroupedBatchResult
        if not isinstance(value, GroupedBatchResult):
            value = GroupedBatchResult(value, origin="local")
        value.data_validated = True
    return value


def api_stage_force_refresh(stage):
    runtime_context = get_runtime_context()
    if stage == "polished":
        return bool(
            runtime_context.force_refresh_api_cache
            or runtime_context.force_refresh_polish_cache
        )
    if stage == "grouped":
        return bool(
            runtime_context.force_refresh_api_cache
            or runtime_context.force_refresh_group_cache
        )
    return False


def run_cached_api_batch(
    stage,
    cache_context,
    dependency,
    runner,
    encoder=lambda value: value,
    decoder=lambda value: value,
    fallback_categories=(),
    provider_snapshot=None,
    validator=None,
    diagnostics=None,
    resume=None,
):
    """逐批保存成功的 DashScope 结果；单批失败不会拖累其余批次缓存。"""
    owner = get_runtime_context()
    from ..subtitle_rules.grouping_contract import runtime_task_binding
    task_binding = runtime_task_binding(owner)
    def require_current():
        if (get_runtime_context() is not owner or bool(getattr(owner.cancellation_token,'is_cancelled',False))
                or stage in {"grouped", "grouped_local"} and runtime_task_binding(owner) != task_binding):
            from .service import CancelledError
            raise CancelledError('已取消或被替换的任务不能读取/写入本次校对结果。')
    require_current()
    if stage not in ("polished", "grouped", "grouped_local"):
        raise ValueError(f"不支持的 API 逐批缓存阶段：{stage}")
    from ..providers.asr_provider_snapshot import GroupedBatchResult, GROUP_CACHE_VERSION, task_provider_snapshot
    strict_group = stage == "grouped"
    grouped_data = stage in {"grouped", "grouped_local"}
    if strict_group and provider_snapshot is None:
        provider_snapshot = task_provider_snapshot("group")
    signature = cache_stage_signature(stage, provider_snapshot=provider_snapshot)
    if stage == "polished":
        from ..glossary.adaptive_delivery import input_signature
        hint = input_signature(stage, owner, dependency)
        if hint:
            signature = stable_digest([signature, hint])
    as_given, dependency = dependency, settled(dependency)
    batch_id = (diagnostics or {}).get("batch_id", stable_digest(dependency)[:12])
    def key_of(asked):
        return stable_digest(
            {
                "identity": cache_context["identity"],
                "stage_signature": signature,
                "dependency": asked,
            }
        )
    batch_key = key_of(dependency)
    batch_dir = os.path.join(cache_context["cache_dir"], "api_batches", stage)
    cache_path = os.path.join(batch_dir, f"{batch_key}.json")
    saved_path, asked = cache_path, dependency
    if not os.path.isfile(cache_path):
        # The request names the film: the same question asked under an earlier name was paid for as well.
        # A task begun before 2026-12-25 resumes with its rows, and its keys hold their moments.
        from .film_cache import earlier_wordings
        for earlier in ([as_given] if as_given != dependency else []) + earlier_wordings(dependency, cache_context):
            path = os.path.join(batch_dir, f"{key_of(earlier)}.json")
            if os.path.isfile(path):
                saved_path, asked = path, earlier
                break
    if diagnostics is not None:
        diagnostics.update(cache_key=batch_key, cache_version=GROUP_CACHE_VERSION, cache_hit=False)
    cached_partial = None
    if not api_stage_force_refresh(stage):
        try:
            with open(saved_path, "r", encoding="utf-8") as file:
                payload = json.load(file)
            if (
                payload.get("schema") == CACHE_SCHEMA_VERSION
                and payload.get("identity") == cache_context["identity"]
                and payload.get("signature") == signature
                and payload.get("dependency_hash") == stable_digest(asked)
                and (not strict_group or (
                    payload.get("provider_fingerprint") == provider_snapshot.fingerprint
                    and payload.get("producer") == "ai"
                    and payload.get("validation") == "source_contract_v1"
                ))
            ):
                decoded = decoder(payload.get("data"))
                if grouped_data and (validator is None or not validator(decoded)):
                    raise ValueError("Cached grouped text no longer matches immutable input")
                require_current()
                partial = stage == 'polished' and bool(getattr(decoded, 'failures', {}))
                if not partial:
                    extend_review_items(payload.get("review_items", []))
                print(f"      [逐批缓存命中] {stage} batch={batch_id} status={payload.get('result_status', 'legacy')}")
                record_run_event("CACHE_ACCEPTED", stage=f"{stage}_batch", batch_id=batch_id, path=saved_path, reason="fingerprint_match,model_hash_match,upstream_hash_match,schema_match")
                record_run_event("cache_hit", stage=f"{stage}_batch", batch_id=batch_id, path=saved_path)
                if diagnostics is not None:
                    diagnostics["cache_hit"] = True
                if grouped_data:
                    return GroupedBatchResult(decoded, origin=payload.get("producer", "local"),
                        validated=strict_group or payload.get("producer") == "local_fast",
                        cache_hit=True, data_validated=True, result_status=payload.get("result_status"))
                # A new recognition asks again for what failed in an earlier one: the key or the balance may be in order now.
                another_run = partial and payload.get("job_id") != owner.job_id
                if partial and resume is not None:
                    cached_partial = decoded
                    cached_partial.another_run = another_run
                elif not another_run:
                    if partial:
                        extend_review_items(payload.get("review_items", []))
                    return decoded
            if cached_partial is None:
                record_run_event("CACHE_REJECTED", stage=f"{stage}_batch", batch_id=batch_id, path=cache_path, reason="signature_or_dependency_mismatch")
        except FileNotFoundError:
            record_run_event("CACHE_REJECTED", stage=f"{stage}_batch", batch_id=batch_id, path=cache_path, reason="missing_artifact")
        except OSError:
            record_run_event("CACHE_REJECTED", stage=f"{stage}_batch", batch_id=batch_id, path=cache_path, reason="artifact_unreadable")
        except (ValueError, TypeError, KeyError):
            record_run_event("CACHE_REJECTED", stage=f"{stage}_batch", batch_id=batch_id, path=cache_path, reason="artifact_validation_failed")

    with capture_review_items() as batch_review_items:
        value = resume(cached_partial) if cached_partial is not None else runner()
        if cached_partial is not None and value is cached_partial:
            # No replacement was requested. Keep the failed range visible on
            # cold reopen, and let a later successful repair remove the warning.
            extend_review_items(payload.get("review_items", []))
    require_current()
    if grouped_data and (validator is None or not validator(value)):
        from ..subtitle_rules.grouping_contract import GroupingContractError
        raise GroupingContractError("断句批次结果未通过来源契约；未提交或缓存。")
    require_current()
    extend_review_items(batch_review_items)
    used_fallback = any(
        item.get("category") in set(fallback_categories)
        for item in batch_review_items
    )
    if stage == 'polished' and getattr(value, 'failures', {}):
        used_fallback = True
    validated_ai = not strict_group or (
        getattr(value, "origin", None) == "ai" and getattr(value, "validated", False)
        and validator is not None and validator(value)
    )
    persist_polish_state = stage == 'polished' and hasattr(value, 'succeeded') and hasattr(value, 'failures')
    if (not used_fallback and validated_ai) or persist_polish_state:
        require_current()
        os.makedirs(batch_dir, exist_ok=True)
        atomic_write_json(
            cache_path,
            {
                "schema": CACHE_SCHEMA_VERSION,
                "created_at": time.time(),
                "identity": cache_context["identity"],
                "signature": signature,
                "dependency_hash": stable_digest(dependency),
                **({'result_state': 'partial' if value.failures else 'validated',
                    'retained_ids': sorted(value.failures), 'succeeded_ids': sorted(value.succeeded),
                    'job_id': owner.job_id}
                   if persist_polish_state else {}),
                **({"provider_fingerprint": provider_snapshot.fingerprint,
                    "cache_version": GROUP_CACHE_VERSION, "producer": "ai", "result_status":getattr(value,"result_status",None),
                    "validation": "source_contract_v1"} if strict_group else {}),
                **({"producer": "local_fast", "validation": "source_contract_v1"}
                    if stage == "grouped_local" and getattr(value, "origin", "") == "local_fast"
                    and getattr(value, "validated", False) else {}),
                "review_items": batch_review_items,
                "data": encoder(value),
            },
        )
        print(f"      [逐批缓存写入] {stage} batch={batch_id}")
        record_run_event("cache_write", stage=f"{stage}_batch", batch_id=batch_id, path=cache_path)
    else:
        print(f"      [逐批缓存跳过] {stage} batch={batch_id} origin={getattr(value, 'origin', 'unvalidated')} 云端成功缓存不接收本地回退。")
        record_run_event("cache_skip_fallback", stage=f"{stage}_batch", batch_id=batch_id, cache_key=batch_key,
                         result_origin=getattr(value, "origin", "unvalidated"))
    if grouped_data:
        if not isinstance(value, GroupedBatchResult):
            value = GroupedBatchResult(value, origin="local")
        value.data_validated = True
    return value


def cached_stage_is_valid(stage, cache_context, extra_signature=None):
    """只检查缓存签名，供批量模型预热跳过已完成文件。"""
    signature = cache_stage_signature(stage, extra_signature)
    dependency_hash = stable_digest(settled(extra_signature)) if extra_signature is not None else ""
    cache_path = _stage_cache_path(stage, cache_context, signature, extra_signature)
    try:
        with open(cache_path, "r", encoding="utf-8") as file:
            payload = json.load(file)
        valid = (
            payload.get("schema") == CACHE_SCHEMA_VERSION
            and payload.get("identity") == cache_context["identity"]
            and payload.get("signature") == signature
            and (not dependency_hash or payload.get("dependency_hash") == dependency_hash)
        )
        record_run_event(
            "CACHE_ACCEPTED" if valid else "CACHE_REJECTED",
            stage=stage,
            path=cache_path,
            reason="fingerprint_match,model_hash_match,upstream_hash_match,schema_match" if valid else "signature_or_dependency_mismatch",
        )
        return valid
    except (OSError, ValueError, TypeError):
        record_run_event("CACHE_REJECTED", stage=stage, path=cache_path, reason="missing_artifact")
        return False


def store_cached_stage_value(
    stage,
    cache_context,
    value,
    encoder=lambda value: value,
    extra_signature=None,
    review_items=(),
):
    """写入已经由批量常驻模型算出的阶段结果。

    Also used by the cloud stage when VAD ran beside it (2026-10-22): its
    entry is written once the VAD key is known; ``review_items`` replay on a hit.
    """
    cache_path = _stage_cache_path(stage, cache_context, cache_stage_signature(stage, extra_signature), extra_signature)
    atomic_write_json(
        cache_path,
        {
            "schema": CACHE_SCHEMA_VERSION,
            "created_at": time.time(),
            "identity": cache_context["identity"],
            "signature": cache_stage_signature(stage, extra_signature),
            "dependency_hash": stable_digest(settled(extra_signature)) if extra_signature is not None else "",
            "model_identity": (extra_signature.get("model_identity") if isinstance(extra_signature, dict) else ""),
            "runtime_version": (extra_signature.get("runtime_version") if isinstance(extra_signature, dict) else "") or PIPELINE_BUILD_ID,
            "upstream_artifact_hashes": (extra_signature.get("upstream_artifact_hashes") if isinstance(extra_signature, dict) else {}),
            "review_items": list(review_items),
            "data": encoder(value),
        },
    )
    record_run_event("cache_write", stage=stage, path=cache_path, source="batch")


def cleanup_old_cache():
    """Compatibility no-op; owned caches use the existing storage maintenance.

    This hook runs inside recognition, after a timeline WAV may have been
    reused. Directory mtimes and retired filenames cannot prove ownership,
    last use or rebuildability, and recursive deletion bypasses active leases.
    IdleStorageMaintenance and the storage settings UI already delegate to
    StorageService, which rechecks those conditions for each registered file.
    Keep this legacy entry callable without starting cleanup in an active job.
    """
