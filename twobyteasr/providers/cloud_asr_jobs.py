"""Resumable native ASR jobs executed inside the existing owned API process."""
from __future__ import annotations

import hashlib
import json
import math
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path
from urllib.parse import urlsplit

from . import response_json
from .qwen31_asr import ASRProtocolError, FLASH, FLASH_MODELS, FILETRANS, QWEN4  # noqa: F401
from .filetrans_result import validate_filetrans_result
from .spark_asr import MODEL as SPARK


def validate_speaker_strategy(endpoint):
    # Native-only is a policy, not a demand for nonexistent model capability.
    # Spark remains a valid primary selection and never starts another model.
    return endpoint


# One recording-file request, and what a longer recording becomes (2026-12-31: a 10 h 46 min stream was refused
# outright, because Qwen-Audio tells speakers apart for at most 2 hours in one file).
WAV_LIMIT_BYTES = 2_000_000_000
CUT_SEARCH_SECONDS = 300
PARTS_AT_ONCE = 3
# The service's words for "this file has no speech": official for a whole file, ordinary for one part of a stream.
NO_SPEECH = {'SUCCESS_WITH_NO_VALID_FRAGMENT', 'ASR_RESPONSE_HAVE_NO_WORDS'}


def filetrans_limit(spec, native):
    """Longest recording, in seconds, that one request of this model takes."""
    hours = min(spec.max_hours, spec.diarization_max_hours) if native else spec.max_hours
    return min(hours * 3600, (WAV_LIMIT_BYTES - 44) / 32000)


def _longest_part(limit):
    """Room for the cut to move to a quiet place without a part passing the limit."""
    return limit - min(CUT_SEARCH_SECONDS, limit / 8)


def worker_timeout(model, samples):
    from .qwen31_asr import filetrans_spec, is_filetrans_model
    from .mosi_asr import MODEL as MOSI_MODEL, worker_timeout_seconds as mosi_timeout
    seconds=samples/16000
    if model==SPARK:return max(3600,seconds+math.ceil(seconds/51)*65+120)
    if model in FLASH_MODELS:return max(3600,math.ceil(seconds/291)*200+120)
    if is_filetrans_model(model):
        spec = filetrans_spec(model)
        parts = math.ceil(seconds / _longest_part(filetrans_limit(spec, spec.diarization)))
        return 9300 * max(1, math.ceil(parts / PARTS_AT_ONCE))
    if model==MOSI_MODEL:return mosi_timeout(seconds)
    return 3600


def public_identity(endpoint):
    from .network_policy import public_url
    hints={k:endpoint.get(k) for k in ('vocabulary','vocabulary_id','vocabulary_model','filetrans_context')}
    # Keys added 2026-10-13 join the hash only when set, so in-flight jobs of
    # the existing Qwen-Audio-3.1 route keep their cache directory.
    hints.update({k:endpoint[k] for k in ('filetrans_language','mosi_keyterms','mosi_diarize','filetrans_diarize',
                                         'requested_language','asr_request_language','strict_language','keep_dialect',
                                         'language_guard_repair','acoustic_scene')
                  if endpoint.get(k) is not None})
    if endpoint.get('asr_request_language'):
        hints['asr_request_language']=endpoint['asr_request_language']
    if endpoint.get('asr_request_generation'):
        hints['asr_request_generation'] = endpoint['asr_request_generation']
    return dict(version=3 if endpoint.get('filetrans_language') or endpoint.get('requested_language') not in {None, 'auto'} else 2,
                provider=endpoint.get('provider'), model=endpoint.get('model'),
                protocol=endpoint.get('protocol'),url=public_url(endpoint.get('url','')),
                speaker_source=endpoint.get('speaker_source','single'),
                native_hints_sha256=hashlib.sha256(json.dumps(hints,
                    ensure_ascii=False,sort_keys=True).encode('utf8')).hexdigest())


def save(path, payload):
    from ..storage.atomic_files import write_text_atomic
    from ..recognition.speaker_evidence import public_evidence
    write_text_atomic(path, json.dumps(public_evidence(payload),ensure_ascii=False,indent=2))


def _job_locator(audio, cache_root):
    """Compute the audio identity once for all aliases of one native request."""
    if getattr(audio,'prepared_pcm',False):
        sound=dict(prepared_source=audio.job_identity,samples=len(audio),sample_rate=16000)
    else:
        from ..recognition.alignment_audio import pcm_digest
        sound=dict(audio_sha256=pcm_digest(audio),samples=len(audio),sample_rate=16000)
    def folder(item):
        identity=dict(public_identity(item),**sound)
        # Account changes invalidate reuse without ever persisting credentials.
        identity['account_fingerprint']=hashlib.sha256(str(item.get('api_key','')).encode()).hexdigest()
        key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
        return Path(cache_root)/'native-asr-v1'/key,identity
    return folder


def job_root(audio, endpoint, cache_root, *, same_request=()):
    """Folder of this paid job. ``same_request``: endpoints whose request to the
    provider would be byte for byte the same; when this endpoint has nothing
    saved yet, the job saved under one of them is continued (2026-12-21)."""
    return _restore_root(_job_locator(audio, cache_root), endpoint, same_request)


def _restore_root(folder, endpoint, same_request):
    def started(path):
        return any(any(path.glob('request-*/' + name)) for name in
                   ('task.json', 'result.json', 'result-receipt.json', 'submission-parameters.json'))
    root,identity=folder(endpoint)
    if same_request and not started(root):
        for item in same_request:
            saved=folder(item)[0]
            if started(saved):return saved
    root.mkdir(parents=True,exist_ok=True)
    save(root/'input.json',identity)
    return root


@contextmanager
def own_job(audio, endpoint, cache_root, *, same_request=()):
    """Only one worker may plan, upload or resume a native job at a time.

    For MOSI, language aliases send the same bytes. Lock the shared name
    before choosing a saved folder. Parallel requests *inside* the plan
    are unaffected. The OS releases the lease when a worker dies.
    """
    from ..recognition.task_journal import FileLease, TaskBusy

    folder = _job_locator(audio, cache_root)
    shared, _ = folder(same_request[0] if same_request else endpoint)
    try:
        lease = FileLease(shared.with_suffix('.lock')).acquire()
    except TaskBusy as exc:
        raise ASRProtocolError('同一录音的云端任务仍在执行，未重复提交。', 'request_in_progress') from exc
    try:
        yield _restore_root(folder, endpoint, same_request)
    finally:
        lease.close()


def _result_record(path, data, task_id):
    # Include the job folder and (for MOSI) the sample-range folder.
    # A syntactically valid JSON file from another recording cannot stand
    # in for this result, even if the task state is no longer readable.
    return dict(version=1, job=path.parent.parent.name + '/' + path.parent.name,
                task_id=task_id, sha256=hashlib.sha256(data).hexdigest())


def save_native_result(path, payload, task_id):
    save(path, payload)
    save(path.with_name('result-receipt.json'), _result_record(path, path.read_bytes(), task_id))


def check_native_resume(path, task_id):
    """Even a lost or unreadable result cannot authorize polling another job."""
    note = path.with_name('result-receipt.json')
    if not note.is_file():
        return
    if not task_id:
        raise ASRProtocolError('已有云端结果回执但缺少任务编号，未重复提交。', 'submission_uncertain')
    try:
        owner = response_json.task_identifier(response_json.loads(note.read_bytes()))
    except ValueError:
        return  # The accepted task ID still permits a fresh GET of that result.
    if owner != str(task_id):
        raise ASRProtocolError('结果回执与任务编号冲突，未改查其他任务。', 'submission_uncertain')


def read_native_result(path, task_id, *, require_receipt=False):
    data = path.read_bytes()
    note = path.with_name('result-receipt.json')
    if note.is_file():
        record = response_json.loads(note.read_bytes())
        owner = response_json.task_identifier(record)
        if record != _result_record(path, data, owner):
            raise ValueError('云端结果与保存时的任务或内容不符。')
        if task_id is not None and owner != str(task_id):
            raise ASRProtocolError('已完成的录音与任务编号冲突，未覆盖结果。', 'submission_uncertain')
    elif require_receipt:
        raise ValueError('云端结果缺少独立回执。')
    return response_json.loads(data)


def _unreadable(exc):
    """The provider answered and was paid; only this program cannot read it. Not a refusal, not a lost connection."""
    from .dashscope_service import ServiceProblem
    error = ASRProtocolError(f'服务商已经返回识别结果，但其中有内容本程序读不懂：{exc}', 'parse_failed')
    error.problem = ServiceProblem(
        'response_unusable', f'服务商已经识别完并返回了结果，不是断线，也没有被拒绝；是结果里有内容本程序读不懂（{exc}）。',
        '结果已保存在本机。更新程序后重新识别，会先读取这份结果，不会重新上传，也不会再次计费。请先不要更改识别设置或词库。',
        code='result_unreadable')
    return error


def verify_compiled_vocabulary(endpoint, vocabulary, client, headers, root):
    """Read the actual workspace binding; a saved model label is not proof."""
    vocabulary_id=endpoint.get('vocabulary_id')
    if not vocabulary_id:return
    base=str(endpoint['url'])
    marker='/api/v1/'
    if marker not in base:
        raise ASRProtocolError('无法确定当前工作空间的热词库查询端点。', 'vocabulary_model_mismatch')
    response=client.post(base.split(marker,1)[0]+'/api/v1/services/audio/asr/customization',
        headers=headers,json=dict(model='speech-biasing',input=dict(action='query_vocabulary',
        vocabulary_id=vocabulary_id)),timeout=(10,60),allow_redirects=False)
    if response.status_code!=200:
        raise ASRProtocolError(f'热词库绑定核对HTTP {response.status_code}；未上传或提交音频。', 'vocabulary_model_mismatch')
    output=response.json().get('output') or {}
    if output.get('status')!='OK' or output.get('target_model')!=endpoint.get('model'):
        raise ASRProtocolError('当前工作空间热词库不可用或绑定了其它模型；未提交音频。','vocabulary_model_mismatch')
    compiled=output.get('vocabulary')
    if not isinstance(compiled,list) or any(not isinstance(x,dict) or not isinstance(x.get('text'),str) for x in compiled):
        raise ASRProtocolError('热词库查询结果缺少有效词条。','invalid_response')
    if len(compiled)+len(vocabulary)>2000:
        raise ASRProtocolError('预编译与本场热词总计超过2000项，已阻止服务端随机采样。','input_limit')
    save(root/'vocabulary-binding.json',dict(target_model=output['target_model'],status=output['status'],
        compiled_count=len(compiled),instantaneous_count=len(vocabulary)))


def filetrans_result_url(output):
    """Result file URL of a SUCCEEDED query, for both documented shapes.

    Qwen-Audio-3.1 Filetrans: ``output.results[]`` with one SUCCEEDED subtask.
    Qwen3-ASR Filetrans: ``output.result.transcription_url`` (example shows a
    plain-http Alibaba OSS URL; it is requested over https instead).
    """
    from urllib.parse import urlsplit, urlunsplit
    if isinstance(output.get('result'),dict) and output['result'].get('transcription_url'):
        url=str(output['result']['transcription_url'])
    else:
        results=output.get('results') or []
        if len(results)!=1 or results[0].get('subtask_status')!='SUCCEEDED':
            raise ASRProtocolError('Filetrans单文件子任务未成功','subtask_failed')
        url=str(results[0].get('transcription_url',''))
    parts=urlsplit(url)
    if parts.scheme=='http' and str(parts.hostname or '').endswith('.aliyuncs.com'):
        url=urlunsplit(('https',)+tuple(parts[1:]))
    return url


def _service_error(response, endpoint, category, suffix=''):
    """A provider refusal explained for a person (balance, key, model, ...)."""
    from .dashscope_service import _json, explain
    problem=explain(response.status_code,_json(response),model=str(endpoint.get('model') or ''),
                    host=urlsplit(str(endpoint.get('url') or '')).hostname or '')
    error=ASRProtocolError(f'{problem.text()}{suffix}（HTTP {response.status_code}'
                           + (f' {problem.code}' if problem.code else '') + '）',category)
    error.problem=problem
    return error


def chunk_ranges(audio, max_seconds=55):
    """Contiguous, nonoverlapping bounded chunks; prefer a quiet recent cut.

    No offsets removed, silence time compressed or textual overlap deduplicated.
    Full samples, including the final tail, belong to exactly one request.
    """
    import numpy as np
    start=0;limit=int(max_seconds*16000)
    while start < len(audio):
        end=min(len(audio),start+limit)
        if end < len(audio) and end-start > 5*16000:
            lo=end-4*16000
            windows=np.asarray(audio[lo:end],dtype=np.float64).reshape(-1,3200)
            quiet=int(np.argmin(np.mean(windows*windows,axis=1)))
            if np.mean(windows[quiet]*windows[quiet]) < .0004:
                end=lo+quiet*3200+1600
        yield start,end
        start=end


def transcribe_chunks(audio, endpoint, cache_root, *, check=lambda:None, progress=lambda *a:None, caller=None,
                      on_rows=None, workers=1, restart_terminal=False):
    from ..recognition.asr import _api_transcription_rows
    from ..recognition.speaker_evidence import scope_request_speakers
    validate_speaker_strategy(endpoint)
    root=job_root(audio,endpoint,cache_root)
    if endpoint['model'] == QWEN4:
        from .qwen4_asr import ranges as request_ranges
        ranges = request_ranges(audio)
    else:
        ranges=list(chunk_ranges(audio,55 if endpoint['model']==SPARK else 295))
    total = len(ranges)
    workers = 1 if endpoint['model'] == SPARK else max(1, min(5, int(workers), total))

    from ..recognition.task_journal import FileLease
    from .adaptive_chunks import dispatch, mark_reply_drained
    from .qwen31_asr import flash
    from .spark_asr import transcribe
    from .qwen4_asr import unanswered
    run = caller or (transcribe if endpoint['model'] == SPARK else flash)

    def uncertain():
        return ASRProtocolError('分片已派发，是否受理未知；核对服务商后才能明确重新提交。', 'submission_uncertain')

    def normalize(payload, start, end):
        if not isinstance(payload, dict):
            raise ValueError('ASR chunk must be an object')
        if 'content_blocked' in payload:
            return [dict(start=start/16000, end=end/16000, text='', cloud_gap={
                'provider': endpoint.get('provider'), 'reason': 'content_blocked', 'detail': str(payload['content_blocked']),
            })]
        if 'no_words' in payload:
            if not isinstance(payload['no_words'], str) or not payload['no_words'].strip() or any(
                    payload.get(k) for k in ('text', 'segments', 'words')):
                raise ValueError('Conflicting ASR silence receipt')
            return [dict(start=start/16000, end=end/16000, text='', cloud_gap={
                'provider': endpoint.get('provider'), 'reason': 'provider_no_words', 'detail': payload['no_words'],
            })]
        if (not any(k in payload for k in ('text', 'segments', 'words'))
                or not isinstance(payload.get('text', ''), str)
                or any(not isinstance(payload.get(k, []), list) for k in ('segments', 'words'))):
            raise ValueError('Malformed ASR chunk')
        if endpoint['model'] in FLASH_MODELS:
            payload = dict(payload)
            payload.setdefault('timestamp_source', 'qwen31_native' if endpoint['model'] == FLASH else 'qwen30_native')
        return _api_transcription_rows(payload, dict(start=start/16000, end=end/16000))

    def load_or_request(job, active):
        index, (start, end) = job
        path = root/f'chunk-{start}-{end}.json'
        marker = path.with_suffix('.pending')
        active()
        with FileLease(path.with_suffix('.lock')):
            damaged = []
            for saved in (path, path.with_suffix('.hold')):
                if not saved.is_file():
                    continue
                try:
                    converted = normalize(response_json.loads(saved.read_text('utf8')), start, end)
                except (ValueError, OSError, TypeError, OverflowError, RecursionError, ASRProtocolError):
                    damaged.append(saved)
                    continue
                return index, converted, 'cached', None
            if (damaged or marker.exists()) and not restart_terminal:
                return index, None, 'failed', uncertain()
            if damaged:
                # Only an explicit restart may replace an ambiguous paid file.
                # A failed archive blocks dispatch and leaves the receipt untouched.
                import shutil
                import uuid
                for saved in damaged:
                    previous = saved.with_name(f'previous-{saved.stem}-{uuid.uuid4().hex}{saved.suffix}')
                    shutil.copyfile(saved, previous)
            chunk_endpoint = {**endpoint,'audit_root':str(root/'evidence'),'audit_request':f'chunk-{index}',
                              'language_request_index':index,'language_request_range':[start/16000,end/16000]}
            def before_send():
                active()
                save(marker, {'state':'dispatching','chunk':index})

            if caller is None and endpoint['model'] in FLASH_MODELS:
                chunk_endpoint['_before_chunk_post'] = before_send
            else:
                before_send()
            try:
                payload = run(audio[start:end],chunk_endpoint,check=active)
            except Exception as exc:
                if isinstance(exc, ASRProtocolError) and exc.category == 'CLIENT_ERROR' and str(exc) == 'ASR_RESPONSE_HAVE_NO_WORDS':
                    payload = {'no_words':str(exc)}
                elif endpoint['model'] == QWEN4 and (kept := unanswered(exc)):
                    payload = kept
                else:
                    refused = getattr(exc,'transport_not_dispatched',False) or getattr(exc,'definite_rejection',False) or getattr(exc,'category','') in {
                        'input_limit','configuration_error','authentication','invalid_language'}
                    if refused or (caller is not None and getattr(exc,'category','') != 'submission_uncertain'):
                        marker.unlink(missing_ok=True)
                    elif marker.exists() and getattr(exc,'category','') != 'submission_uncertain':
                        exc = uncertain()
                    return index, None, 'failed', exc
            # This also covers injected callers and acknowledged silence.
            # No in-flight request or uncertain submission reaches here.
            mark_reply_drained()
            # Commit completed responses even if cancellation raced their arrival.
            try:
                save(path,payload)
            except OSError:
                save(path.with_suffix('.hold'),payload)
            marker.unlink(missing_ok=True)
            return index, normalize(payload, start, end), 'received', None

    if not restart_terminal:
        for start,end in ranges:
            path = root/f'chunk-{start}-{end}.json'
            if path.with_suffix('.pending').exists() and not path.exists() and not path.with_suffix('.hold').exists():
                raise uncertain()
    rows = {}
    failures = {}

    def consume(completion):
        check()  # A late answer may be saved, but never published after cancellation.
        index, converted, state, error = completion
        if error:
            failures[index] = error
            return
        if state == 'cached':
            progress('cached', len(rows), total)
        if converted and converted[0].get('cloud_gap', {}).get('reason') == 'provider_no_words':
            progress('provider_no_words',len(rows),total)
        if any(row.get('speaker') is not None for row in converted):
            converted=scope_request_speakers(converted,index,total)
        rows[index] = converted
        # 2026-10-15: each finished chunk's text shows while the rest run.
        if on_rows is not None:on_rows(index,total,converted)
        progress('completed',len(rows),total)

    def limit_changed(limit,reason):
        from ..recognition.cache import record_run_event
        record_run_event('cloud_asr_concurrency',limit=limit,reason=reason,model=endpoint['model'])
        progress('concurrency_'+reason,len(rows),total)

    dispatch(enumerate(ranges), workers, load_or_request, consume, check,
             lambda: progress('request',len(rows),total), limit_changed)
    if failures:
        first = min(failures)
        error = failures[first]
        save(root/'failure.json',dict(chunk=first,completed_chunks=len(rows), failed_chunks=sorted(failures),
             category=getattr(error,'category','request_failed'),
             message='本块失败；成功块已保留。下一次显式重试仅请求未完成块。'))
        raise error
    return [row for index in sorted(rows) for row in rows[index]]


def _upload_audio(storage, payload, progress, extension='wav'):
    """Upload with byte progress when the storage reports it (all real ones do)."""
    import inspect
    try:
        reports='progress' in inspect.signature(storage.upload_audio).parameters
    except (TypeError,ValueError):
        reports=False
    if not reports:
        return storage.upload_audio(payload,extension)
    return storage.upload_audio(payload,extension,progress=lambda sent,total:progress('upload_bytes',sent,total))


def _saved_task(root):
    """The task record of one request, or nothing when there is none or it cannot be read."""
    try:
        state = response_json.loads((root/'task.json').read_bytes())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _part_folder(root, index, start, end):
    """Named by its samples, so a finished part is found again however the parts are numbered."""
    return next(iter(sorted(root.glob(f'request-*-{start}-{end}'))), root/f'request-{index:03d}-{start}-{end}')


def _filetrans_parts(audio, root, limit, storage):
    """Sample ranges of the requests. A saved plan is kept: other cuts would not find what was already paid for."""
    from . import upload_sound
    from .audio_request_ranges import plan_ranges
    length = len(audio)
    path = root/'plan.json'
    if path.is_file():
        try:
            parts = [(row['start'], row['end']) for row in response_json.loads(path.read_bytes())['requests']]
            if (parts and parts[0][0] == 0 and parts[-1][1] == length
                    and all(type(a) is int and type(b) is int and a < b for a, b in parts)
                    and all(a[1] == b[0] for a, b in zip(parts, parts[1:]))):
                return parts
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if any((root/name).exists() for name in ('task.json', 'result.json', 'submission-parameters.json')):
        return [(0, length)]
    # The provider's temporary space takes smaller files than the recognition itself; it says how small.
    room = getattr(storage, 'max_upload_bytes', None)
    if room is not None:
        compressed = bool(upload_sound.encoder())
        size = upload_sound.upload_bytes(length, compressed=compressed)
        if size > 100_000_000 and 2_000_000 <= (most := room()) < size:
            limit = min(limit, length / 16000 * most / size * .98)
    parts = plan_ranges(audio, single_seconds=limit, max_seconds=_longest_part(limit),
                        search_seconds=limit - _longest_part(limit))
    if any(b - a > limit * 16000 for a, b in parts):
        raise ASRProtocolError('录音没有切成服务接受的长度，没有上传任何音频。', 'input_limit')
    known = {folder.name.split('-', 2)[2] for folder in root.glob('request-*-*-*') if folder.is_dir()}
    if not known <= {f'{a}-{b}' for a, b in parts}:
        raise ASRProtocolError('已保存的分段计划损坏，与提交过的分段不符，未重复提交。', 'submission_uncertain')
    if len(parts) > 1:
        save(path, dict(limit_seconds=round(limit, 3), requests=[dict(start=a, end=b) for a, b in parts]))
    return parts


def filetrans(audio, endpoint, cache_root, storage, *, check=lambda:None, progress=lambda *a:None,
              client=None, max_wait=7200, sleep=time.sleep, auto_delete=True, restart_terminal=False, on_rows=None):
    """Recognize a recording of any length. One request when the model takes it whole; otherwise parts cut at quiet
    places, each a saved task of its own. ``on_rows(index, total, rows)`` gets the rows of each part as it finishes.
    """
    from . import network_policy
    client=client or network_policy
    import numpy as np
    samples = np.asarray(audio)
    if samples.ndim != 1 or not all(np.isfinite(samples[i:i+2**24]).all() for i in range(0, len(samples), 2**24)):
        raise ASRProtocolError('Filetrans输入必须是有效的16kHz单声道分析音频。', 'input_limit')
    duration=len(audio)/16000
    from .qwen31_asr import filetrans_spec
    spec=filetrans_spec(endpoint.get('model'))
    model=spec.model
    # 2026-11-12: Qwen Audio 3.1 from the official Qwen API asks for speakers
    # only when the user turned them on (``filetrans_diarize``; absent = as before).
    native=(spec.diarization and endpoint.get('speaker_source') in {'native','filetrans'}
            and endpoint.get('filetrans_diarize') is not False)
    if not duration:
        raise ASRProtocolError('这段录音没有声音数据。', 'input_limit')
    if '/api/v1/' not in str(endpoint.get('url') or ''):
        raise ASRProtocolError('Filetrans端点缺少当前工作空间API根路径；已阻止使用其它地域默认查询地址。','input_limit')
    parameters = {'channel_id': [0]}
    if spec.diarization: parameters['diarization_enabled'] = native
    if spec.word_timestamps == 'enable_words':
        # Word timestamps are opt-in for Qwen3-ASR Filetrans (default false).
        parameters['enable_words'] = True
    if endpoint.get('filetrans_language'):
        from .qwen31_asr import filetrans_language_parameters
        parameters.update(filetrans_language_parameters(model, endpoint['filetrans_language']))
    if spec.vocabulary:
        for key in ('vocabulary', 'vocabulary_id'):
            if endpoint.get(key): parameters[key] = endpoint[key]
        if endpoint.get('vocabulary_id') and endpoint.get('vocabulary_model') != model:
            raise ASRProtocolError('预编译热词库未绑定当前录音文件识别模型。', 'vocabulary_model_mismatch')
    vocabulary = parameters.get('vocabulary') or {}
    if not isinstance(vocabulary, dict) or len(vocabulary) > 2000 or any(
            not isinstance(k,str) or not k or isinstance(v,bool) or v not in (1,2,3,4,5,50)
            for k,v in vocabulary.items()):
        raise ASRProtocolError('Filetrans原生热词格式或权重非法。', 'input_limit')
    context = (endpoint.get('filetrans_context') or []) if spec.context else []
    if not isinstance(context,list) or len(context) > 5:
        raise ASRProtocolError('Filetrans上下文消息超过接口限制。', 'input_limit')
    for message in context:
        if not isinstance(message,dict) or message.get('role') != 'user' or not isinstance(message.get('content'),list):
            raise ASRProtocolError('Filetrans领域上下文必须是user/input_text消息。', 'input_limit')
        pieces=message['content']
        if any(not isinstance(p,dict) or p.get('type')!='input_text' or not isinstance(p.get('text'),str) for p in pieces) or sum(len(p['text']) for p in pieces)>400:
            raise ASRProtocolError('Filetrans每轮上下文不得超过400字符，已阻止尾部静默截断。', 'input_limit')
    with own_job(audio, endpoint, cache_root) as root:
        parts = _filetrans_parts(samples, root, filetrans_limit(spec, native), storage)
        if len(parts) == 1:
            return _filetrans_owned(audio, endpoint, root, storage, spec, parameters, context, client,
                                    check, progress, max_wait, sleep, auto_delete, restart_terminal)

        def recognize(index, note, submitting):
            start, end = parts[index]
            folder = _part_folder(root, index, start, end)
            folder.mkdir(exist_ok=True)
            request = dict(endpoint, language_request_index=index, language_request_range=[start/16000, end/16000])
            return _filetrans_owned(samples[start:end], request, folder, storage, spec, parameters, context, client,
                                    check, note, max_wait, sleep, auto_delete, restart_terminal,
                                    part=(index, len(parts), start/16000), submitting=submitting)

        rows = _filetrans_all_parts(root, parts, recognize, endpoint, check, progress, on_rows)
        if native:
            save(root/'speaker-scope.json', dict(requests=len(parts), cross_request_identity='unconfirmed',
                 note='每段请求的说话人编号只在该段内有效；跨段是否同一人需要声纹比对或人工确认。'))
        return rows


class _NotSent(Exception):
    """This part stopped before its upload: another one failed, or nothing may be sent yet."""


def _filetrans_all_parts(root, parts, recognize, endpoint, check, progress, on_rows):
    """Finish every part, with a few at the provider at once, and return all rows on the recording's clock.

    What is saved is read first, so a part that must not be sent again stops the task before anything new is paid
    for. Parts are uploaded and submitted one at a time: a refused key or an empty balance ends it at the first.
    After an error nothing new is sent, but what the provider already has is waited for and kept; a later run
    continues from there.
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from functools import partial
    from ..recognition.asr_request_budget import gap
    from .mosi_asr import _Board
    total = len(parts)
    board = _Board(total, progress)
    lock, sending = threading.Lock(), threading.Lock()
    finished, errors, began, queue = {}, [], {}, []

    def failed(error):
        with lock:
            if error not in errors:
                errors.append(error)

    @contextmanager
    def turn(index):
        # In the recording's order, however the threads wake up.
        while queue[0] != index or not sending.acquire(timeout=.1):
            check()
            time.sleep(.02)
        try:
            if errors:
                raise _NotSent
            yield
        except _NotSent:
            raise
        except BaseException as exc:
            failed(exc)  # before the next part gets its turn
            raise
        finally:
            queue.remove(index)
            sending.release()

    @contextmanager
    def nothing_yet():
        raise _NotSent
        yield

    def folder(index):
        return _part_folder(root, index, *parts[index])

    def at_provider(index):
        state = _saved_task(folder(index))
        return bool(state.get('task_id')) and state.get('status') in {'PENDING', 'RUNNING', 'SUCCEEDED'}

    def attempt(index, submitting):
        start, end = (edge / 16000 for edge in parts[index])

        def note(state, done=0, size=0):
            state = {'RUNNING': 'PROCESSING', 'SUCCEEDED': 'SUCCESS', 'CANCELED': 'FAILED'}.get(state, state)
            details = None
            if state in board.WAITING:
                waited = time.monotonic() - began.setdefault(index, time.monotonic())
                details = dict(remote_waited_seconds=waited, request_audio_seconds=end - start)
            board.report(index, state, done, size, details)

        try:
            rows = None if _saved_task(folder(index)).get('no_speech') else recognize(index, note, submitting)
        except _NotSent:
            return
        except BaseException as exc:  # noqa: BLE001 - the others are waited for; the first error is raised
            if not (isinstance(exc, ASRProtocolError) and _saved_task(folder(index)).get('no_speech')):
                if isinstance(exc, ASRProtocolError):
                    clock = '–'.join(f'{int(t)//3600}:{int(t)//60%60:02d}:{int(t)%60:02d}' for t in (start, end))
                    exc.args = (f'第 {index + 1} / {total} 段（{clock}）：{exc}',)
                failed(exc)
                return
            rows = None
        if rows is None:
            rows = [gap(start, end, index, total, endpoint.get('provider') or 'api', 'provider_no_words')]
        with lock:
            finished[index] = rows
            if on_rows is not None:
                on_rows(index, total, rows)
        board.report(index, 'completed')

    for index in range(total):
        if not at_provider(index) or (folder(index)/'result.json').is_file():
            check()
            attempt(index, nothing_yet)
    if not errors:
        waiting = sorted((i for i in range(total) if i not in finished), key=lambda i: (not at_provider(i), i))
        queue.extend(index for index in waiting if not at_provider(index))

        def send_and_wait(index):
            try:
                attempt(index, partial(turn, index))
            finally:
                if index in queue:  # It ended before its turn came; the next one must not wait for it.
                    queue.remove(index)

        with ThreadPoolExecutor(max_workers=PARTS_AT_ONCE, thread_name_prefix='filetrans-part') as pool:
            for future in [pool.submit(copy_context().run, send_and_wait, index) for index in waiting]:
                future.result()
    if errors:
        raise errors[0]
    check()
    return [row for index in range(total) for row in finished[index]]


def _filetrans_owned(audio, endpoint, root, storage, spec, parameters, context, client,
                     check, progress, max_wait, sleep, auto_delete, restart_terminal,
                     part=(0, 1, 0.), submitting=nullcontext):
    """One request: upload, submit once, wait, keep the result. ``part``: its index, how many there are, and the
    second it starts at. ``submitting`` is held from the upload until the provider's answer is on disk."""
    from ..recognition.asr import _filetrans_task_url, _filetrans_task_rows, _api_transcription_rows
    from ..recognition.speaker_evidence import scope_request_speakers
    duration = len(audio) / 16000
    model = spec.model
    native = parameters.get('diarization_enabled', False)
    vocabulary = parameters.get('vocabulary') or {}
    state_path=root/'task.json';raw_path=root/'result.json'
    damaged_state = False
    try:
        state = response_json.loads(state_path.read_text('utf8')) if state_path.is_file() else {}
        if not isinstance(state, dict):
            raise ValueError('task record must be an object')
        if state.get('task_id') is not None:
            state['task_id'] = response_json.task_identifier(state)
        if 'status' in state and not isinstance(state['status'], str):
            raise ValueError('task record has invalid status')
    except ValueError as exc:
        if not raw_path.is_file():
            raise ASRProtocolError('Filetrans 提交回执损坏，未重复提交。', 'submission_uncertain') from exc
        # Recover only a separately verified result. Do not overwrite damaged
        # state, submit another job, or delete a storage object on this path.
        damaged_state = True
        state = {}
    headers={'Authorization':'Bearer '+endpoint['api_key']}
    check()
    repairs = None
    if raw_path.is_file():
        try:
            payload = read_native_result(raw_path, state.get('task_id'), require_receipt=damaged_state)
            repairs = validate_filetrans_result(payload, duration)
            converted = _filetrans_task_rows(payload, duration)
        except (ValueError, ASRProtocolError) as exc:
            if getattr(exc, 'category', None) == 'submission_uncertain':
                raise
            repairs = None
            if damaged_state:
                raise ASRProtocolError('Filetrans 提交回执和结果无法核对，未重复提交。', 'submission_uncertain') from None
            # A bad download is still evidence. Fetch it again only by the
            # saved task ID, never by starting a new paid transcription.
            if not state.get('task_id'):
                raise _unreadable(exc) from exc
        else:
            progress('cached_result',0,1)
    if repairs is None:
        check_native_resume(raw_path, state.get('task_id'))
        # A usable download above is enough to finish. Without it, an
        # accepted request whose receipt vanished must not become a new POST.
        if (not state.get('task_id')
                and state.get('status') not in {'UPLOADED','SUBMITTING','REJECTED','FAILED','CANCELED','UNKNOWN'}
                and (state_path.exists() or (root/'submission-parameters.json').exists()
                     or (root/'result-receipt.json').exists())):
            raise ASRProtocolError('Filetrans 提交记录缺少任务编号，已阻止自动重提。', 'submission_uncertain')
        if state.get('status')=='SUBMITTING' and not state.get('task_id') and restart_terminal:
            # The user checked their account and explicitly chose to submit again.
            import uuid
            save(root/('previous-task-'+uuid.uuid4().hex+'.json'),state)
            state={k:v for k,v in state.items() if k in {'object_key','created_at','native_diarization','storage_kind'}}
            state['status']='UPLOADED';save(state_path,state)
            progress('explicit_restart_uncertain',0,1)
        if state.get('status')=='SUBMITTING' and not state.get('task_id'):
            raise ASRProtocolError('上次提交是否受理未知，已阻止自动重复收费；需核对账户任务后显式处理', 'submission_uncertain')
        if state.get('status') in {'FAILED','CANCELED','UNKNOWN'}:
            if not restart_terminal:
                raise ASRProtocolError('已保存远端终态 '+state['status']+'；请显式重新开始识别', 'remote_terminal')
            import uuid
            save(root/('previous-task-'+uuid.uuid4().hex+'.json'),state)
            state={k:v for k,v in state.items() if k in {'object_key','created_at','native_diarization','storage_kind'}}
            state['status']='UPLOADED';save(state_path,state)
            progress('explicit_restart_terminal',0,1)
        if not state.get('task_id'):
            with submitting():
                verify_compiled_vocabulary(endpoint,vocabulary,client,headers,root)
                # The provider's own temporary upload expires after 48 hours; an
                # object that was uploaded but never submitted is uploaded again.
                max_age=getattr(storage,'max_object_age_seconds',None)
                if state.get('object_key') and max_age and time.time()-float(state.get('created_at') or 0)>max_age:
                    state={k:v for k,v in state.items() if k not in {'object_key','created_at'}}
                if not state.get('object_key'):
                    from .upload_sound import prepare
                    progress('compressing',0,1)
                    sound,extension=prepare(audio,check=check)
                    progress('uploading',0,1)
                    stored=_upload_audio(storage,sound,progress,extension)
                    del sound
                    # State owns an object key, never a signed URL.
                    state=dict(status='UPLOADED',object_key=stored.key,created_at=time.time(),native_diarization=native,
                               upload_format=extension,
                               storage_kind=getattr(storage,'kind','oss'))
                    save(state_path,state)
                url=storage.create_download_url(state['object_key'],ttl_seconds=86400)
                storage.verify_download_url(url)
                check()
                inputs={'file_urls':[url]} if spec.input_field=='file_urls' else {'file_url':url}
                if context: inputs['context'] = context
                def submission_record():
                    save(root/'submission-parameters.json',dict(model=model, input_field=spec.input_field,
                         parameters=parameters, context=context, hint_counts=endpoint.get('hint_counts', {}),
                         vocabulary_dropped=endpoint.get('filetrans_vocabulary_dropped') or [],
                         storage_kind=getattr(storage,'kind','oss')))
                submission_record()
                from .dashscope_service import OSS_RESOLVE_HEADER, needs_oss_resolve
                if needs_oss_resolve(url): headers={**headers,**OSS_RESOLVE_HEADER}
                from .asr_language_control import record_request
                record_request(endpoint, parameters)
                check()
                state['status']='SUBMITTING';save(state_path,state)
                try:
                    response=client.post(endpoint['url'],headers={**headers,'X-DashScope-Async':'enable'},
                        json=dict(model=model,input=inputs,parameters=parameters),
                        timeout=(10,60),allow_redirects=False)
                except Exception as exc:
                    if getattr(exc, 'transport_not_dispatched', False):
                        state['status']='UPLOADED'
                        save(state_path, state)
                    raise
                if response.status_code!=200:
                    # Explicit auth/limit/validation refusal is safe to retry on a
                    # later user run. 5xx may have accepted a job: retain uncertainty.
                    state.update(status='REJECTED' if response.status_code in {400,401,403,404,413,422,429} else 'SUBMITTING',
                                 http_status=response.status_code);save(state_path,state)
                    raise _service_error(response,endpoint,'submission_failed')
                try:
                    receipt = response_json.http_json(response)
                    output = receipt.get('output') if isinstance(receipt, dict) else None
                    task_id = response_json.task_identifier(output)
                except ValueError as exc:
                    raise ASRProtocolError('Filetrans提交响应缺少唯一 task_id，禁止自动重提。', 'submission_uncertain') from exc
                state.update(task_id=task_id,status=str(output.get('task_status') or 'PENDING'))
                save(state_path,state)
        from . import poll_backoff
        import requests
        retries = 0
        deadline=time.monotonic()+max_wait
        try:
            while True:
                check()
                if time.monotonic()>=deadline:
                    raise ASRProtocolError('本地轮询达到时限；task_id已保存，继续将查询原任务','poll_timeout')
                try:
                    response=client.get(_filetrans_task_url(endpoint,state['task_id']),headers=headers,
                                        timeout=poll_backoff.timeout(deadline),allow_redirects=False)
                except (requests.exceptions.ConnectionError, requests.exceptions.Timeout, ConnectionError, TimeoutError):
                    retries += 1
                    if retries > 6:
                        raise
                    progress('network_retry', retries, 6)
                    poll_backoff.wait(retries, deadline, check, sleep)
                    continue
                if poll_backoff.transient(response.status_code) and retries < 6:
                    retries += 1
                    progress('network_retry', retries, 6)
                    poll_backoff.wait(retries, deadline, check, sleep, response)
                    continue
                retries = 0
                if response.status_code!=200:
                    raise _service_error(response,endpoint,'poll_failed','（task_id 已保存，未重新提交）')
                try:
                    answer = response_json.http_json(response)
                    output = answer.get('output') if isinstance(answer, dict) else None
                    response_json.task_identifier(output, expected=state['task_id'])
                except ValueError as exc:
                    raise ASRProtocolError('Filetrans 查询结果与已受理任务不符，已保留任务编号。') from exc
                status=output.get('task_status')
                if status=='UNKNOWN':
                    # Official meaning: the task does not exist or has expired
                    # (task records and results are kept 24 hours).
                    state.update(status='UNKNOWN',last_poll_at=time.time());save(state_path,state)
                    raise ASRProtocolError('百炼查不到这个任务（不存在或已超过官方保留的24小时）；未自动重新提交。','remote_unknown')
                if status not in {'PENDING','RUNNING','SUCCEEDED','FAILED','CANCELED'}:
                    raise ASRProtocolError('Filetrans未知任务状态','invalid_response')
                state.update(status=status,last_poll_at=time.time());save(state_path,state)
                from .provider_diagnostics import redact_diagnostics
                save(root/'last-poll.json',dict(task_id=state['task_id'],status=status,
                     code=output.get('code'),message=redact_diagnostics(str(output.get('message') or '')),
                     subtask_statuses=[{'status':r.get('subtask_status'),'code':r.get('code'),
                                       'message':redact_diagnostics(str(r.get('message') or ''))}
                                      for r in output.get('results') or []]))
                silent = NO_SPEECH & {str(r.get('code')) for r in [output, *(output.get('results') or [])]}
                if silent and status in {'SUCCEEDED','FAILED'}:
                    state['no_speech']=min(silent);save(state_path,state)
                progress(status,0,1)
                if status in {'FAILED','CANCELED'}:
                    failure=next((r for r in output.get('results') or [] if r.get('code')),output)
                    if status=='FAILED' and (failure.get('code') or failure.get('message')):
                        from .dashscope_service import explain
                        problem=explain(None,{'code':failure.get('code'),'message':failure.get('message')},
                                        model=model,host=urlsplit(str(endpoint.get('url') or '')).hostname or '')
                        error=ASRProtocolError('远端识别任务失败：'+problem.text(),'remote_terminal')
                        error.problem=problem
                        raise error
                    raise ASRProtocolError('Filetrans远端任务 '+status,'remote_terminal')
                if status=='SUCCEEDED':
                    url=filetrans_result_url(output)
                    from ..glossary.glossary_skill import is_safe_web_url
                    if not is_safe_web_url(url)[0]:
                        raise ASRProtocolError('Filetrans结果URL不安全','invalid_result_url')
                    # No bearer token is sent to the separate signed result host.
                    result=client.get(url,timeout=(10,60),allow_redirects=False)
                    if result.status_code!=200:
                        raise ASRProtocolError(f'结果获取HTTP {result.status_code}；保留原task_id','result_fetch_failed')
                    try:
                        payload = response_json.http_json(result)
                    except ValueError as exc:
                        raise ASRProtocolError('Filetrans 结果格式损坏，已保留任务编号。', 'parse_failed') from exc
                    save_native_result(raw_path, payload, state['task_id'])
                    # The finished task reports its billed usage (audio duration).
                    from .api_usage import record_api_call
                    record_api_call(stage='asr',provider=endpoint.get('provider',''),model=model,
                                    usage=answer.get('usage') if isinstance(answer,dict) else None,
                                    request_mode='dashscope_filetrans')
                    break
                for _ in range(20):check();sleep(.1)
        except BaseException:
            # Only PENDING can be cancelled. RUNNING remains recoverable and may
            # continue billing remotely; do not claim server cancellation.
            try:
                check()
            except BaseException:
                state['local_cancel_requested']=True;save(state_path,state)
                if state.get('status')=='PENDING':
                    try:
                        result=client.post(_filetrans_task_url(endpoint,state['task_id'])+'/cancel',
                                           headers=headers,timeout=(1,2),allow_redirects=False)
                        state['cancel_requested']=result.status_code==200
                        state['remote_cancel_confirmed'] = False
                        if state['cancel_requested']:
                            try:
                                receipt = response_json.http_json(result)
                                if isinstance(receipt, str):
                                    # The dedicated endpoint also returns an opaque cancellation receipt.
                                    state['remote_cancel_confirmed'] = bool(receipt.strip())
                                elif isinstance(receipt, dict):
                                    output = receipt.get('output')
                                    response_json.task_identifier(receipt, expected=state['task_id'])
                                    response_json.task_identifier(output, expected=state['task_id'])
                                    state['remote_cancel_confirmed'] = output.get('task_status') == 'CANCELED'
                            except ValueError:
                                pass  # Local cancellation still stands. Resume the same task next time.
                        if state['remote_cancel_confirmed']: state['status']='CANCELED'
                        save(state_path,state)
                    except Exception:pass
                progress('remote_cancel_confirmed' if state.get('remote_cancel_confirmed') else
                         'local_cancel_remote_unconfirmed',0,1)
            raise
    check()
    if repairs is None:
        try:
            repairs = validate_filetrans_result(payload, duration)
            converted = _filetrans_task_rows(payload, duration)
        except (ValueError, ASRProtocolError) as exc:
            raise _unreadable(exc) from exc
    if any(repairs.values()):
        if not damaged_state:
            state['word_timing_repair'] = repairs
            save(state_path, state)
        from ..recognition.cache import record_run_event
        record_run_event('filetrans_word_timing_repair', **repairs)
    converted['timestamp_source'] = spec.timestamp_source
    index, total, offset = part
    try:
        rows=_api_transcription_rows(converted,dict(start=offset,end=offset+duration))
    except ValueError as exc:
        raise _unreadable(exc) from exc
    if any(row.get('speaker') is not None for row in rows):
        rows=scope_request_speakers(rows,index,total)
    # Cleanup only after result is durable and parsed; failed polling never
    # deletes an upload the accepted task may still need to read.
    if auto_delete and state.get('object_key') and not state.get('object_deleted'):
        try:
            storage.delete_object(state['object_key'],strict=True);state['object_deleted']=True;save(state_path,state)
        except Exception:
            state['cleanup_pending']=True;save(state_path,state)
    return rows
