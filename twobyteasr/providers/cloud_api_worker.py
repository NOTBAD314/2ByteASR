"""Owned cloud ASR request process body. Credentials arrive only through stdin.

The same body runs in three launch forms (see ``cloud_worker_command``):

* packaged app: ``2ByteASR.exe --asr-api-worker`` (no PyTorch runtime needed);
* source checkout: the GUI's own interpreter running ``asr_api_worker.py``;
* never the managed model runtime: cloud recognition must work on a machine
  that has no local model environment at all (2026-10-13).

Only HTTP clients, numpy and the project's own modules are imported here.
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

REMOTE_CANCEL_STATES = frozenset({
    'remote_cancel_confirmed', 'local_cancel_remote_unconfirmed', 'local_cancel_remote_continues',
})


def remote_cancel_receipt(event):
    """What still counts from a worker whose run was cancelled: where the
    provider's side of each request stands, never a late transcript."""
    if not isinstance(event, dict):
        return False
    if event.get('kind') in {'remote_task_accepted', 'remote_submission_withdrawn'}:
        return True
    return event.get('kind') == 'asr_progress' and (event.get('payload') or {}).get('state') in REMOTE_CANCEL_STATES


class OwedReceipts:
    """Uploads whose task id has not come back yet, from a worker's events."""
    def __init__(self):
        self.requests = set()

    def note(self, event):
        key = str((event.get('payload') or {}).get('client_request_id') or '')
        if event.get('kind') == 'remote_submission_intent':
            self.requests.add(key)
        elif event.get('kind') in {'remote_task_accepted', 'remote_submission_withdrawn'}:
            self.requests.discard(key)

    def __bool__(self):
        return bool(self.requests)


def cloud_worker_command(install_root=None) -> list[str]:
    """Command that starts this worker without the local model runtime."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--asr-api-worker"]
    from ..runtime_paths import detect_install_root
    # Source worktrees can share model/tools directories with an older
    # installation. The worker must speak this checkout's pipe protocol.
    source = Path(__file__).resolve().parents[2]
    if install_root is None and (source / 'asr_api_worker.py').is_file():
        return [sys.executable, "-u", str(source / "asr_api_worker.py")]
    root = Path(install_root) if install_root is not None else detect_install_root()
    worker = root / "asr_api_worker.py"
    if (root / "workers" / worker.name).is_file():
        worker = root / "workers" / worker.name
    if not worker.is_file():
        raise RuntimeError(f"云端识别 worker 脚本缺失：{worker}")
    return [sys.executable, "-u", str(worker)]


def run(request: dict) -> list:
    import numpy as np
    import subtitle_core as legacy
    from ..recognition import asr
    from ..recognition.run_context import RuntimeContext, activate_runtime_context
    from ..recognition.cache import run_event_observer
    if request.get('prepared_source'):
        from ..recognition.streaming_audio import PreparedPCMReader
        def source_check():
            if Path(request['cancel_file']).exists():raise RuntimeError('本地识别已取消，远端任务可能继续。')
        audio=PreparedPCMReader(request['prepared_source'],check=source_check)
    else:
        audio = np.load(request['audio_array'], mmap_mode='r')
    chunks = [dict(audio=(audio[row['offset']:row['offset'] + row['samples']], 16000),
                   start=row['start'], end=row['end']) for row in request['chunks']]
    asr.CLOUD_BATCH_WORKERS = request['workers']
    legacy.RUNTIME_SETTINGS = request['settings']
    lock = threading.Lock()
    # Usage of this request belongs to the step it serves (2026-10-15).
    usage_stage = ('asr_language_repair' if (request.get('endpoint') or {}).get('language_guard_repair')
                   else 'asr_primary' if request.get('publish_primary') else 'asr_review')

    def event(kind, payload):
        if kind not in {'cue_delta', 'asr_progress', 'asr_reference_delta', 'api_usage', 'asr_request_retry',
                        'asr_retry_sweep', 'asr_request_split', 'asr_batch_stopped', 'cloud_asr_timing_repaired', 'asr_phase_timing', 'asr_language_request',
                        'asr_shard_ready', 'mosi_scheduler', 'remote_submission_intent', 'remote_task_accepted',
                        'remote_submission_withdrawn',
                        'filetrans_word_timing_repair'}:
            return
        if kind == 'api_usage' and payload.get('stage') == 'asr':
            payload = dict(payload, stage=usage_stage)
        with lock:
            print('[2BYTEASR_API] ' + json.dumps(dict(kind=kind, payload=payload), ensure_ascii=False), flush=True)

    context = RuntimeContext(job_id=request['job_id'], speaker_source=request.get('speaker_source', 'single'),
                             requested_language=request.get('requested_language', 'auto'))
    with activate_runtime_context(context), run_event_observer(event):
        if not request.get('native_job'):
            if request.get('stream_ready_rows'):
                context.primary_ready_callback=lambda payload:event('asr_shard_ready',payload)
            endpoint = request['endpoint']
            if request.get('restart_terminal') is True:
                endpoint = dict(endpoint, _restart_terminal=True)
            if request.get('cache_root'):
                # A connection test brings a throwaway place: its sound must be sent every time.
                endpoint = dict(endpoint, audit_root=request['cache_root'])
            return asr._transcribe_qwen_api(request['source_path'], chunks, publish_primary=request['publish_primary'],
                                            _endpoint=endpoint, _context=request['context'])
        from .cloud_asr_jobs import filetrans, transcribe_chunks
        from .qwen31_asr import is_filetrans_model
        from .mosi_asr import MODEL as MOSI_MODEL, transcribe as mosi_transcribe
        from ..runtime_paths import user_data_root
        from .llm_config import validate_qwen_asr_endpoint
        endpoint = request['endpoint']
        validate_qwen_asr_endpoint(endpoint)

        def check():
            if Path(request['cancel_file']).exists():
                raise RuntimeError('本地识别已取消；远端受理任务需按回执核对')

        # Setup-dialog tests pass a throwaway cache so they never reuse (or
        # leave behind) a recognition job of a real project.
        cache = Path(request.get('cache_root') or (Path(user_data_root()) / 'cache' / 'asr-jobs'))

        counters = dict(done=0, total=1, reported_at=0.0)

        def progress(state, done, total, details=None):
            if state == 'upload_bytes':
                # Bytes sent so far, at most twice a second, under the current request's counters.
                import time
                now = time.monotonic()
                if now - counters['reported_at'] < .5 and done < total:
                    return
                counters['reported_at'] = now
                # MOSI's parallel requests add which ones it has and the request counts (2026-10-23).
                event('asr_progress', dict(dict(completed_batches=counters['done'], total_batches=counters['total']),
                                           **(details or {}), backend=endpoint['provider'], model=endpoint['model'],
                                           state='uploading', uploaded_bytes=int(done), upload_bytes_total=int(total)))
                return
            counters.update(done=done, total=total)
            # MOSI adds how long the provider has had the task (2026-10-23).
            event('asr_progress', dict(details or {}, backend=endpoint['provider'], model=endpoint['model'],
                                       state=state, completed_batches=done, total_batches=total))

        partial = {}

        def show_rows(index, total, rows):
            # Each finished request's text, as provisional cues (or review evidence).
            from ..recognition.asr_progress import PrimaryProgress
            if 'tracker' not in partial:
                partial['tracker'] = PrimaryProgress(request['source_path'], total, backend=endpoint['provider'],
                                                     publish_primary=bool(request.get('publish_primary')))
            partial['tracker'].complete(index, rows, force=True)

        def on_rows(index, total, rows):
            show_rows(index, total, rows)
            if request.get('publish_primary'):
                event('asr_shard_ready', dict(request_index=index, request_total=total, rows=rows))

        from .recording_catalog import SERVICES
        if endpoint.get('protocol') in SERVICES:
            from .recording_pipeline import recognize
            return recognize(audio, endpoint, cache, request, progress, check, on_rows, event)
        if is_filetrans_model(endpoint['model']):
            storage = filetrans_storage(request, endpoint)
            return filetrans(audio, endpoint, cache, storage, progress=progress, check=check, on_rows=show_rows,
                             auto_delete=bool(request['settings'].get('models', {}).get('oss_auto_delete', True)),
                             restart_terminal=bool(request.get('restart_terminal')))
        if endpoint['model'] == MOSI_MODEL:
            # The user's explicit "重新提交" confirmation (completion page) must
            # reach MOSS Pro too; without it a saved terminal/uncertain task is
            # never resubmitted (no double charge).
            from ..system.task_resources import task_budget
            budget = task_budget()
            return mosi_transcribe(audio, endpoint, cache, progress=progress, check=check,
                                   restart_terminal=bool(request.get('restart_terminal')), on_rows=on_rows,
                                   parallel=budget.moss_active, upload_parallel=budget.upload_workers,
                                   adaptive_ceiling=max(budget.moss_active,budget.moss_ceiling),
                                   resplit_blocked=bool(request.get('resplit_blocked')),
                                   on_timing=lambda data: event('asr_phase_timing', data))
        return transcribe_chunks(audio, endpoint, cache, progress=progress, check=check, on_rows=on_rows,
                                 workers=request['workers'], restart_terminal=bool(request.get('restart_terminal')))


def filetrans_storage(request: dict, endpoint: dict):
    """Where 录音文件识别 audio goes: the provider's temporary space (the
    default since 2026-10-28) or the user's own OSS bucket when chosen or set
    up. A bucket whose AccessKey is missing stops before anything is uploaded."""
    from .api_setup_catalog import MISSING_UPLOAD_MESSAGE, UPLOAD_OWN_OSS, UPLOAD_PROVIDER, resolve_upload_mode
    from .dashscope_service import DashScopeTemporaryStorage, ServiceProblem
    from .qwen31_asr import ASRProtocolError
    credentials = tuple(request.get('storage_credentials') or ())
    models = (request.get('settings') or {}).get('models', {}) or {}
    mode = resolve_upload_mode(models, str(endpoint.get('provider') or ''),
                               has_oss_credentials=bool(credentials) and all(credentials))

    def not_ready(message):
        error = ASRProtocolError(message, 'input_limit')
        error.problem = ServiceProblem('file_access', message, '打开“申请与设置 API”完成设置后再开始识别；没有上传任何音频。',
                                       code='upload_route_missing')
        return error

    if mode == UPLOAD_OWN_OSS:
        from .temp_audio_storage import oss_storage_from_settings
        storage = oss_storage_from_settings(request['settings'], credentials=credentials or None)
        if storage is None:
            raise not_ready('已选择“我自己的 OSS 私有存储”，但 OSS 还没设置完整（Bucket、地域与 AccessKey）。')
        return storage
    if mode != UPLOAD_PROVIDER:
        raise not_ready(MISSING_UPLOAD_MESSAGE)
    return DashScopeTemporaryStorage(api_url=str(endpoint.get('url') or ''), api_key=str(endpoint.get('api_key') or ''),
                                     model=str(endpoint.get('model') or ''))


def write_results(request: dict, results: list) -> None:
    path = Path(request['output'])
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'results': results}, ensure_ascii=False), 'utf8')
    temporary.replace(path)


def _ensure_stdio() -> None:
    """A windowed (GUI-subsystem) packaged app starts children with no
    sys.stdin/stdout even though the parent attached pipes; bind them.

    Streams that do exist are switched to UTF-8: the parent always writes
    UTF-8, but the frozen app ignores ``PYTHONIOENCODING`` and opens real
    pipes in the ANSI code page. On a 936 (GBK) Windows a Chinese folder name
    then swallowed a path backslash and the request failed to parse with
    ``Invalid \\escape`` before anything was uploaded (2026-10-14).
    """
    _bind_missing_stdio()
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            reconfigure(encoding='utf-8')


def _bind_missing_stdio() -> None:
    if sys.stdin is not None and sys.stdout is not None and sys.stderr is not None:
        return
    import io
    import os
    if os.name != 'nt':
        for number, attribute, mode in ((0, 'stdin', 'r'), (1, 'stdout', 'w'), (2, 'stderr', 'w')):
            if getattr(sys, attribute) is None:
                setattr(sys, attribute, os.fdopen(os.dup(number), mode, encoding='utf-8', buffering=1))
        return
    import ctypes
    import msvcrt
    kernel32 = ctypes.windll.kernel32
    for number, attribute, flags in ((-10, 'stdin', os.O_RDONLY), (-11, 'stdout', os.O_WRONLY),
                                     (-12, 'stderr', os.O_WRONLY)):
        if getattr(sys, attribute) is not None:
            continue
        handle = kernel32.GetStdHandle(number)
        if handle in (0, -1, None):
            if attribute == 'stdin':
                raise SystemExit('--asr-api-worker needs a request on stdin')
            setattr(sys, attribute, open(os.devnull, 'w', encoding='utf-8'))
            continue
        stream = os.fdopen(msvcrt.open_osfhandle(handle, os.O_BINARY | flags), 'rb' if attribute == 'stdin' else 'wb',
                           buffering=0)
        setattr(sys, attribute, io.TextIOWrapper(stream, encoding='utf-8', write_through=True))


def main() -> int:
    _ensure_stdio()
    import os
    from . import cloud_http_post
    if os.environ.pop(cloud_http_post.ROLE, None) == '1':
        return cloud_http_post.serve(sys.stdin.buffer, sys.stdout.buffer)
    try:
        request = json.loads(sys.stdin.read())
        write_results(request, run(request))
    except Exception as exc:
        from .provider_diagnostics import redact_diagnostics
        problem = getattr(exc, 'problem', None)
        if problem is None and getattr(exc, 'category', '') in RESUBMIT_CATEGORIES:
            from .dashscope_service import ServiceProblem
            # Which request, its task id and the provider's own reason
            # (2026-10-23: a user saw only the generic sentence).
            detail = str(getattr(exc, 'remote_detail', '') or '')
            problem = ServiceProblem('resubmit_needed', RESUBMIT_CATEGORIES[exc.category] + (' ' + detail if detail else ''),
                                     RESUBMIT_ACTIONS.get(exc.category, RESUBMIT_ACTION), code=exc.category)
        elif problem is None and getattr(exc, 'category', '') == 'content_rejected':
            # Refused at upload: no task was created, so nothing to resubmit.
            from .dashscope_service import ServiceProblem
            problem = ServiceProblem('content_blocked', str(exc), CONTENT_BLOCKED_ACTION, code='content_rejected')
        if problem is not None:
            # One machine-readable line first so the window can show the real
            # cause (and a fix link) instead of a truncated log tail.
            print(ERROR_MARKER + json.dumps(dict(category=problem.category, message=problem.message,
                                                 action=problem.action, link=problem.link, code=problem.code,
                                                 resubmit=getattr(exc, 'category', '') in RESUBMIT_CATEGORIES),
                                            ensure_ascii=False), file=sys.stderr)
        print(redact_diagnostics(str(exc)), file=sys.stderr)
        return 1
    return 0


ERROR_MARKER = '[2BYTEASR_API_ERROR] '
# Saved remote states that are never resubmitted automatically (no double charge).
RESUBMIT_CATEGORIES = {
    'remote_terminal': '上次提交的云端识别任务已结束但没有成功（失败或已取消）。',
    'remote_unknown': '服务商查不到上次的识别任务（不存在或已超过官方保留的 24 小时）。',
    'submission_uncertain': '上次提交时连线中断，无法确认服务商是否已经受理；为避免重复收费没有自动重新提交。',
    'content_blocked': '在线识别服务的内容安全审查拦下了一段音频，这一段没有字幕。',
    # 2026-12-31: HTTP 200 and a full answer were called a lost connection.
    'response_unusable': '服务商已经返回识别结果（通常已计费），不是断线；是这份结果里有内容本程序读不懂。为避免重复收费没有自动重新提交。',
}
RESUBMIT_ACTION = '要再试，可在完成页按“重试失败项”并确认重新提交；重新提交会再次上传并可能再次计费。'
# The provider's content review stopped the audio itself (2026-10-24): the
# same audio sent again is very likely stopped again, so no retry is advised.
CONTENT_BLOCKED_ACTION = ('同一段音频原样重新提交多半还会被拦下，也可能再次计费，不建议直接重试。'
                          '可以改用本地识别，或换别的在线识别服务，再重新识别这个视频。')
RESPONSE_UNUSABLE_ACTION = ('返回的原文已保存在本机缓存：更新程序后重新识别，会先读取这份结果，不会再次计费。'
                            '要现在重新提交，可在完成页按“重试失败项”并确认；重新提交会再次上传并可能再次计费。')
RESUBMIT_ACTIONS = {'content_blocked': CONTENT_BLOCKED_ACTION, 'response_unusable': RESPONSE_UNUSABLE_ACTION}


def failure_from_text(text: str) -> dict | None:
    """The explained provider problem a failed worker reported, if any.

    The marker is found anywhere, not only at a line start: a failed media
    result stores its error with whitespace collapsed to one line, so the
    completion page's "retry failed items" never saw a resubmit request and
    every retry was refused again (2026-10-15).
    """
    text = str(text or '')
    start = text.find(ERROR_MARKER)
    if start < 0:
        return None
    try:
        value, _end = json.JSONDecoder().raw_decode(text, start + len(ERROR_MARKER))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None
