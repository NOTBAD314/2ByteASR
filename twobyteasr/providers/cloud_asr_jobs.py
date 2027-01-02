"""Resumable native ASR jobs executed inside the existing owned API process."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlsplit

from ..storage.half_characters import whole
from .qwen31_asr import ASRProtocolError, FLASH, FLASH_MODELS, FILETRANS  # noqa: F401
from .spark_asr import MODEL as SPARK


def validate_speaker_strategy(endpoint):
    # Native-only is a policy, not a demand for nonexistent model capability.
    # Spark remains a valid primary selection and never starts another model.
    return endpoint


def worker_timeout(model, samples):
    import math
    from .qwen31_asr import is_filetrans_model
    from .mosi_asr import MODEL as MOSI_MODEL, worker_timeout_seconds as mosi_timeout
    seconds=samples/16000
    if model==SPARK:return max(3600,seconds+math.ceil(seconds/51)*65+120)
    if model in FLASH_MODELS:return max(3600,math.ceil(seconds/291)*200+120)
    if is_filetrans_model(model):return 9300
    if model==MOSI_MODEL:return mosi_timeout(seconds)
    return 3600


def public_identity(endpoint):
    from .network_policy import public_url
    hints={k:endpoint.get(k) for k in ('vocabulary','vocabulary_id','vocabulary_model','filetrans_context')}
    # Keys added 2026-10-13 join the hash only when set, so in-flight jobs of
    # the existing Qwen-Audio-3.1 route keep their cache directory.
    hints.update({k:endpoint[k] for k in ('filetrans_language','mosi_keyterms','mosi_diarize','filetrans_diarize',
                                         'requested_language','asr_request_language','strict_language','keep_dialect',
                                         'language_guard_repair')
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


def keep(path, payload):
    """Save what the provider has already answered. A full disk does not throw away a paid answer:
    this run goes on from memory, and the next save writes the same record again."""
    try:
        save(path, payload)
        return True
    except OSError as exc:
        import logging
        logging.getLogger(__name__).warning('云端任务记录未保存，继续使用本次结果：%s', exc)
        return False


class JobLease:
    """One process at a time owns a paid job, from reading its record to its result.

    Two windows (or a second installed version) on the same recording used to read 「nothing sent
    yet」 at the same moment and both paid. The second one now waits, then finds the first one's
    task or result. The system frees the lease of a program that has ended."""
    def __init__(self, *, check, progress, sleep, max_wait):
        self.check, self.progress, self.sleep, self.max_wait = check, progress, sleep, max_wait
        self.lease, self.waited = None, False

    def take(self, path):
        from ..recognition.task_journal import wait_for_lease

        def waiting():
            self.waited = True
            self.progress('waiting_for_slot',0,1)
        self.lease = wait_for_lease(path, stopped=lambda: self.check() and False, waiting=waiting, sleep=self.sleep,
                                    seconds=self.max_wait)
        if self.lease is None:
            raise ASRProtocolError('同一段录音正由另一个窗口识别；没有重复提交，请稍后再继续。','poll_timeout')

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.lease is not None:
            self.lease.close()


def job_root(audio, endpoint, cache_root, *, same_request=(), lease=None):
    """Folder of this paid job. ``same_request``: endpoints whose request to the
    provider would be byte for byte the same; when this endpoint has nothing
    saved yet, the job saved under one of them is continued (2026-12-21)."""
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
    def started(path):
        return any(path.glob('request-*/task.json')) or any(path.glob('request-*/result.json'))
    if lease is not None:      # requests that are byte for byte the same share one lease
        lease.take(folder(same_request[0] if same_request else endpoint)[0].with_suffix('.lock'))
    root,identity=folder(endpoint)
    if same_request and not started(root):
        for item in same_request:
            saved=folder(item)[0]
            if started(saved):return saved
    root.mkdir(parents=True,exist_ok=True)
    save(root/'input.json',identity)
    return root


def validate_filetrans_result(payload, duration):
    """Validate structure and sentence times; normalize word evidence in this in-memory copy."""
    import math
    repairs = dict(clipped=0, discarded=0)
    from .qwen31_asr import seconds
    if not isinstance(payload,dict) or not isinstance(payload.get('transcripts'),list):
        raise ASRProtocolError('Filetrans结果缺少transcripts', 'parse_failed')
    for transcript in payload['transcripts']:
        if not isinstance(transcript,dict) or not isinstance(transcript.get('sentences'),list):
            raise ASRProtocolError('Filetrans句列表格式非法', 'parse_failed')
        for sentence in transcript.get('sentences',[]):
            if not isinstance(sentence,dict): raise ASRProtocolError('Filetrans句格式非法','parse_failed')
            start,end=seconds(sentence.get('begin_time')),seconds(sentence.get('end_time'))
            # A zero-length sentence/word is a point the provider measured, not
            # a reason to throw away a paid job (2026-10-14); reversed or
            # out-of-range times still are.
            if not 0 <= start <= end <= duration + .1:
                raise ASRProtocolError('Filetrans原生句时间非法或越出提交音频', 'invalid_timing')
            if not isinstance(sentence.get('words',[]),list):
                raise ASRProtocolError('Filetrans词列表格式非法','parse_failed')
            kept = []
            for word in sentence.get('words',[]):
                if not isinstance(word,dict): raise ASRProtocolError('Filetrans词格式非法','parse_failed')
                ws, we = word.get('begin_time'), word.get('end_time')
                if any(type(t) not in (int, float) or not math.isfinite(t) for t in (ws, we)):
                    raise ASRProtocolError('Filetrans词时间数据缺失或格式非法', 'parse_failed')
                lo, hi = max(sentence['begin_time'], ws), min(sentence['end_time'], we)
                if hi < lo:
                    repairs['discarded'] += 1
                    continue
                if (lo, hi) != (ws, we):
                    repairs['clipped'] += 1
                    word = dict(word, begin_time=lo, end_time=hi)
                kept.append(word)
            if 'words' in sentence:
                sentence['words'] = kept
    return repairs


def name_refused_sentences(sentences, duration, held, *, offset=0.0):
    """One impossible sentence time makes Filetrans and Flash refuse the whole reply. The sentences that
    caused it go to ``held`` with their times as sent, so the task's report names them."""
    from ..recognition.asr import _api_transcription_rows
    from ..recognition.held_sentences import NO_TIME, OUTSIDE, as_sent
    from ..recognition.provider_values import milliseconds, rows_of, spoken
    fine, aside, position = [], [], 0
    for sentence in rows_of(sentences):
        if not isinstance(sentence, dict) or not spoken(sentence.get('text')).strip():
            continue
        text, given = spoken(sentence['text']), (sentence.get('begin_time'), sentence.get('end_time'))
        numbers = [None if isinstance(value, str) else milliseconds(value) for value in given]
        start, end = numbers
        if None in numbers or end < start:
            reason = NO_TIME
        else:
            reason = '' if 0 <= start and end <= duration + .1 else OUTSIDE
        if reason:
            aside.append(dict(position=position, text=text, reason=reason, speaker=sentence.get('speaker_id'), sent_times=[
                [as_sent(value) if number is None else round(number, 3) for value, number in zip(given, numbers)]]))
        else:
            fine.append(dict(text=text, start=start, end=max(start, min(end, duration))))
        position += 1
    if aside:
        _api_transcription_rows(dict(text='', words=[], segments=fine, set_aside=aside),
                                dict(start=offset, end=offset + duration), held)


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
    ranges=list(chunk_ranges(audio,55 if endpoint['model']==SPARK else 295))
    total = len(ranges)
    workers = 1 if endpoint['model'] == SPARK else max(1, min(5, int(workers), total))

    from ..recognition.task_journal import FileLease
    from .adaptive_chunks import dispatch
    from .qwen31_asr import flash
    from .spark_asr import transcribe
    run = caller or (transcribe if endpoint['model'] == SPARK else flash)

    def uncertain():
        return ASRProtocolError('分片已派发，是否受理未知；核对服务商后才能明确重新提交。', 'submission_uncertain')

    def load_or_request(job, active):
        index, (start, end) = job
        path = root/f'chunk-{start}-{end}.json'
        marker = path.with_suffix('.pending')
        active()
        with FileLease(path.with_suffix('.lock')):
            if path.is_file():
                return index, json.loads(path.read_text('utf8')), 'cached', None
            if marker.exists() and not restart_terminal:
                return index, None, 'failed', uncertain()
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
                else:
                    refused = getattr(exc,'transport_not_dispatched',False) or getattr(exc,'definite_rejection',False) or getattr(exc,'category','') in {
                        'input_limit','configuration_error','authentication','invalid_language'}
                    if refused or (caller is not None and getattr(exc,'category','') != 'submission_uncertain'):
                        marker.unlink(missing_ok=True)
                    elif marker.exists() and getattr(exc,'category','') != 'submission_uncertain':
                        exc = uncertain()
                    return index, None, 'failed', exc
            # Commit completed responses even if cancellation raced their arrival.
            if keep(path,payload):
                marker.unlink(missing_ok=True)
            return index, payload, 'received', None

    if not restart_terminal:
        for start,end in ranges:
            path = root/f'chunk-{start}-{end}.json'
            if path.with_suffix('.pending').exists() and not path.exists():
                raise uncertain()
    rows = {}
    failures = {}
    from ..recognition import held_sentences
    held = held_sentences.Ledger(provider=endpoint.get('provider'), model=endpoint.get('model'))

    def consume(completion):
        index, payload, state, error = completion
        start, end = ranges[index]
        if error:
            failures[index] = error
            if getattr(error, 'refused_sentences', None):
                name_refused_sentences(error.refused_sentences, (end-start)/16000, held, offset=start/16000)
            return
        if state == 'cached':
            progress('cached', len(rows), total)
        if endpoint['model'] in FLASH_MODELS:
            payload.setdefault('timestamp_source', 'qwen31_native' if endpoint['model'] == FLASH else 'qwen30_native')
        if payload.get('no_words'):
            progress('provider_no_words',len(rows),total)
            converted=[dict(start=start/16000, end=end/16000, text='', cloud_gap={
                'provider': endpoint.get('provider'), 'reason': 'provider_no_words', 'detail': payload['no_words'],
            })]
        else:
            converted=_api_transcription_rows(payload,dict(start=start/16000,end=end/16000),held)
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
    held_sentences.announce(held.rows())
    if failures:
        first = min(failures)
        error = failures[first]
        save(root/'failure.json',dict(chunk=first,completed_chunks=len(rows), failed_chunks=sorted(failures),
             category=getattr(error,'category','request_failed'),
             message='本块失败；成功块已保留。下一次显式重试仅请求未完成块。'))
        raise error
    return [row for index in sorted(rows) for row in rows[index]]


def _upload_audio(storage, payload, progress):
    """Upload with byte progress when the storage reports it (all real ones do)."""
    import inspect
    try:
        reports='progress' in inspect.signature(storage.upload_audio).parameters
    except (TypeError,ValueError):
        reports=False
    if not reports:
        return storage.upload_audio(payload,'wav')
    return storage.upload_audio(payload,'wav',progress=lambda sent,total:progress('upload_bytes',sent,total))


def _saved_state(root):
    """The job's record. One that is lost or broken after its request was prepared counts as sent with an
    unknown answer: never sent again by itself, and a finished result beside it can still be read."""
    try:
        state = json.loads((root/'task.json').read_text('utf8'))
    except (FileNotFoundError, ValueError):
        state = None
    if isinstance(state, dict):
        return state
    prepared = any((root/name).is_file() for name in ('task.json', 'submission-parameters.json'))
    return {'status':'SUBMITTING'} if prepared else {}


def filetrans(audio, endpoint, cache_root, storage, *, check=lambda:None, progress=lambda *a:None,
              client=None, max_wait=7200, sleep=time.sleep, auto_delete=True, restart_terminal=False):
    with JobLease(check=check, progress=progress, sleep=sleep, max_wait=max_wait) as lease:
        return _filetrans(audio, endpoint, cache_root, storage, lease, check=check, progress=progress, client=client,
                          max_wait=max_wait, sleep=sleep, auto_delete=auto_delete, restart_terminal=restart_terminal)


def _filetrans(audio, endpoint, cache_root, storage, lease, *, check, progress, client, max_wait, sleep, auto_delete,
               restart_terminal):
    from . import network_policy
    from ..recognition.asr import _pcm16_wav_bytes, _filetrans_task_url, _filetrans_task_rows, _api_transcription_rows
    from ..recognition.speaker_evidence import scope_request_speakers
    client=client or network_policy
    import numpy as np
    samples = np.asarray(audio)
    if samples.ndim != 1 or not np.isfinite(samples).all():
        raise ASRProtocolError('Filetrans输入必须是有效的16kHz单声道分析音频。', 'input_limit')
    duration=len(audio)/16000
    from .qwen31_asr import filetrans_spec
    spec=filetrans_spec(endpoint.get('model'))
    model=spec.model
    # 2026-11-12: Qwen Audio 3.1 from the official Qwen API asks for speakers
    # only when the user turned them on (``filetrans_diarize``; absent = as before).
    native=(spec.diarization and endpoint.get('speaker_source') in {'native','filetrans'}
            and endpoint.get('filetrans_diarize') is not False)
    if not 0 < duration <= spec.max_hours*3600:
        raise ASRProtocolError(f'录音文件识别单个文件最长{spec.max_hours:g}小时（官方限制）；请先缩小识别范围。', 'input_limit')
    if '/api/v1/' not in str(endpoint.get('url') or ''):
        raise ASRProtocolError('Filetrans端点缺少当前工作空间API根路径；已阻止使用其它地域默认查询地址。','input_limit')
    if native and duration>spec.diarization_max_hours*3600:
        raise ASRProtocolError('本模型原生说话人任务限2小时；请先选择不超过2小时的识别范围。', 'input_limit')
    # The source may be a large video, but the submitted object is our own
    # 16-bit mono WAV. Validate that exact container before upload/allocation.
    if len(samples) * 2 + 44 > 2_000_000_000:
        raise ASRProtocolError('实际提交的WAV超过Filetrans 2GB限制。', 'input_limit')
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
    root=job_root(audio,endpoint,cache_root,lease=lease)
    # 「重新提交」 was confirmed for the state seen before the wait, not for what the other run left.
    restart_terminal=restart_terminal and not lease.waited
    state_path=root/'task.json';raw_path=root/'result.json'
    state=_saved_state(root)
    headers={'Authorization':'Bearer '+endpoint['api_key']}
    check()
    from ..recognition import held_sentences
    held=held_sentences.Ledger(provider=endpoint.get('provider'),model=model)
    def refused(problem):
        if problem.category in ('invalid_timing','invalid_response'):
            from ..recognition.provider_values import rows_of
            name_refused_sentences([row for part in rows_of(payload.get('transcripts')) if isinstance(part,dict)
                                    for row in rows_of(part.get('sentences'))],duration,held)
            held_sentences.announce(held.rows())
        return problem
    repairs = None
    durable = True
    if raw_path.is_file():
        try:
            payload = json.loads(raw_path.read_text('utf8'))
            repairs = validate_filetrans_result(payload, duration)
        except (ValueError, ASRProtocolError) as problem:
            # A bad download is still evidence. Fetch it again only by the
            # saved task ID, never by starting a new paid transcription.
            if not state.get('task_id'):
                raise refused(problem) if isinstance(problem, ASRProtocolError) else problem
        else:
            progress('cached_result',0,1)
    if repairs is None:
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
            verify_compiled_vocabulary(endpoint,vocabulary,client,headers,root)
            progress('uploading',0,1)
            # The provider's own temporary upload expires after 48 hours; an
            # object that was uploaded but never submitted is uploaded again.
            max_age=getattr(storage,'max_object_age_seconds',None)
            if state.get('object_key') and max_age and time.time()-float(state.get('created_at') or 0)>max_age:
                state={k:v for k,v in state.items() if k not in {'object_key','created_at'}}
            if not state.get('object_key'):
                stored=_upload_audio(storage,_pcm16_wav_bytes(audio),progress)
                # State owns an object key, never a signed URL.
                state=dict(status='UPLOADED',object_key=stored.key,created_at=time.time(),native_diarization=native,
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
            output=response.json().get('output') or {}
            if not output.get('task_id'):
                raise ASRProtocolError('Filetrans提交响应缺少task_id；禁止自动重提','submission_uncertain')
            state.update(task_id=str(output['task_id']),status=str(output.get('task_status') or 'PENDING'))
            keep(state_path,state)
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
                answer=response.json()
                output=answer.get('output') or {}
                status=output.get('task_status')
                if status=='UNKNOWN':
                    # Official meaning: the task does not exist or has expired
                    # (task records and results are kept 24 hours).
                    state.update(status='UNKNOWN',last_poll_at=time.time());keep(state_path,state)
                    raise ASRProtocolError('百炼查不到这个任务（不存在或已超过官方保留的24小时）；未自动重新提交。','remote_unknown')
                if status not in {'PENDING','RUNNING','SUCCEEDED','FAILED','CANCELED'}:
                    raise ASRProtocolError('Filetrans未知任务状态','invalid_response')
                state.update(status=status,last_poll_at=time.time());keep(state_path,state)
                from .provider_diagnostics import redact_diagnostics
                keep(root/'last-poll.json',dict(task_id=state['task_id'],status=status,
                     code=output.get('code'),message=redact_diagnostics(str(output.get('message') or '')),
                     subtask_statuses=[{'status':r.get('subtask_status'),'code':r.get('code'),
                                       'message':redact_diagnostics(str(r.get('message') or ''))}
                                      for r in output.get('results') or []]))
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
                    payload=whole(result.json())
                    durable=keep(raw_path,payload)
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
                state['local_cancel_requested']=True;keep(state_path,state)
                if state.get('status')=='PENDING':
                    try:
                        result=client.post(_filetrans_task_url(endpoint,state['task_id'])+'/cancel',
                                           headers=headers,timeout=(1,2),allow_redirects=False)
                        state['cancel_requested']=result.status_code==200
                        receipt = result.json() if state['cancel_requested'] else None
                        state['remote_cancel_confirmed'] = (
                            bool(receipt.strip()) if isinstance(receipt, str) else
                            isinstance(receipt, dict) and (receipt.get('output') or {}).get('task_status') == 'CANCELED'
                        )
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
        except ASRProtocolError as problem:
            raise refused(problem)
    if any(repairs.values()):
        state['word_timing_repair'] = repairs
        keep(state_path, state)
        from ..recognition.cache import record_run_event
        record_run_event('filetrans_word_timing_repair', **repairs)
    converted=_filetrans_task_rows(payload,duration)
    converted['timestamp_source'] = spec.timestamp_source
    rows=_api_transcription_rows(converted,dict(start=0,end=duration),held)
    held_sentences.announce(held.rows())
    if any(row.get('speaker') is not None for row in rows):
        rows=scope_request_speakers(rows,0,1)
    # Cleanup only after result is durable and parsed; failed polling never
    # deletes an upload the accepted task may still need to read.
    if auto_delete and state.get('object_key') and not state.get('object_deleted') and durable:
        try:
            storage.delete_object(state['object_key'],strict=True);state['object_deleted']=True
        except Exception:
            state['cleanup_pending']=True
        keep(state_path,state)
    return rows
