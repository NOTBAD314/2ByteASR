"""One owned process with bounded HTTP workers; cancel joins the entire subtree."""
import json
import tempfile
from pathlib import Path


# MAI-Transcribe 2 through OpenRouter (2026-10-25): Azure's ``phraseList.phrases``
# is forwarded as-is and biases recognition toward the glossary (measured: 鸣潮 /
# 今汐 / 无妄者 / 守岸人 right only with it). Microsoft publishes no count limit;
# the head of the ranked list is sent and the rest is reported, never silently cut.
MAI_TRANSCRIBE_2 = 'microsoft/mai-transcribe-2'
MAX_MAI_PHRASES = 100
MAX_MAI_PHRASE_CHARS = 50


def mai_phrase_hints(canonical_terms) -> dict:
    sent, dropped, seen = [], [], set()
    for raw in canonical_terms or ():
        term = str(raw or '').strip()
        if not term or term in seen or '\n' in term or '\r' in term:
            continue
        seen.add(term)
        if len(term) > MAX_MAI_PHRASE_CHARS:
            dropped.append({'term': term, 'reason': 'longer_than_50_characters'})
        elif len(sent) >= MAX_MAI_PHRASES:
            dropped.append({'term': term, 'reason': 'over_100_phrases'})
        else:
            sent.append(term)
    return {'azure_phrases': sent, 'azure_phrases_dropped': dropped[:200],
            'hint_counts': {'phrase_list': len(sent), 'dropped': len(dropped)}}


def cloud_request_hints(endpoint, settings, requested_language=None):
    """Provider hints added to the request (and to its cache identity).

    Bailian Filetrans: per-model hotwords/context/language; MOSS Pro cloud:
    keyterms within the official 20 x 30-character limit; MAI-Transcribe 2
    (OpenRouter → Azure): the glossary as ``phraseList``.
    """
    from .qwen31_asr import filetrans_hints_for_model, is_filetrans_model
    from .mosi_asr import MODEL as MOSI_MODEL, keyterm_hints
    from ..glossary.terminology import recognition_hotwords, runtime_snapshot
    from ..recognition.language_guard import settings_policy
    models = (settings or {}).get('models', {})
    guard = settings_policy(settings, requested_language)
    if is_filetrans_model(endpoint.get('model')):
        hints = filetrans_hints_for_model(endpoint['model'], recognition_hotwords(runtime_snapshot()),
                                          vocabulary_id=(models.get('asr_vocabulary_id', '')
                                                         if not guard['strict'] or guard['language'] == 'zh' else ''),
                                          vocabulary_model=models.get('asr_vocabulary_model', ''),
                                          language=requested_language)
        hints.update(qwen_diarize_hint(endpoint, settings))
        return hints
    from . import qwen4_asr
    if endpoint.get('model') == qwen4_asr.MODEL:
        return dict(qwen4_asr.request_hints(endpoint, recognition_hotwords(runtime_snapshot())),
                    **qwen_diarize_hint(endpoint, settings))
    from .recording_catalog import SERVICES
    if endpoint.get('protocol') in SERVICES:
        terms = list(recognition_hotwords(runtime_snapshot()))
        return dict(recording_terms=terms, hint_counts={'available': len(terms)})
    if endpoint.get('model') == MOSI_MODEL:
        return keyterm_hints(recognition_hotwords(runtime_snapshot()))
    from .mai_transcribe import is_mai_endpoint
    if is_mai_endpoint(endpoint):
        # 2026-12-04: MAI-Transcribe 2.5 and 2, on OpenRouter, Azure Speech or Vercel.
        return mai_phrase_hints(recognition_hotwords(runtime_snapshot()))
    return {}


def qwen_diarize_hint(endpoint, settings):
    """Qwen Audio 3.1 from the official Qwen API: speakers only when turned on.

    2026-11-12 (user): its speaker labels were poor, so the model picker turns
    them off by default (``models.qwen_audio_diarize``). Bailian keeps asking
    for them as before. Qwen-Audio-4-ASR has a switch of its own, on by default
    (2027-01-01, user): with speakers on, the service only gives sentence times.
    """
    from .qwen31_asr import FILETRANS, QWEN4
    if endpoint.get('model') == QWEN4:
        return {'filetrans_diarize': bool(((settings or {}).get('models') or {}).get('qwen_audio_4_diarize', True))}
    if endpoint.get('provider') != 'qwen_cloud_filetrans' or endpoint.get('model') != FILETRANS:
        return {}
    models = (settings or {}).get('models', {}) or {}
    return {'filetrans_diarize': bool(models.get('qwen_audio_diarize', False))}


def cache_hint_signature(endpoint, settings, requested_language=None, *, expected_speakers=None):
    """Cache identity of the new hint keys only (empty for routes that predate them)."""
    import hashlib
    from .qwen31_asr import is_filetrans_model
    from .mosi_asr import MODEL as MOSI_MODEL
    from .asr_language_control import policy
    language_control=policy(endpoint,requested_language)
    from .recording_catalog import SERVICES
    if endpoint.get('protocol') in SERVICES:
        hints = cloud_request_hints(endpoint, settings, requested_language)
        from .recording_catalog import options
        hints.update(language=language_control, protocol=endpoint['protocol'],
                     options=options(endpoint['protocol'], (settings or {}).get('models', {})))
        return {'recording_v1': hashlib.sha256(json.dumps(hints, sort_keys=True).encode()).hexdigest()}
    from . import qwen4_asr
    if endpoint.get('model') == qwen4_asr.MODEL:
        own = qwen4_asr.options((settings or {}).get('models'))
        hints = dict(cloud_request_hints(dict(endpoint, **own), settings, requested_language), **own, language=language_control)
        return {'api_hints_v2': hashlib.sha256(json.dumps(hints, ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()}
    if is_filetrans_model(endpoint.get('model')):
        hints = cloud_request_hints(endpoint, settings, requested_language)
        return {'api_hints_v2': hashlib.sha256(json.dumps(hints, ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()}
    from .mai_transcribe import REQUEST_VERSION, is_mai_endpoint, speaker_limit, uses_fast_requests
    mai = is_mai_endpoint(endpoint)
    if endpoint.get('model') != MOSI_MODEL and not mai:
        signature = {'source_language_constraint':language_control['request_language']} if language_control['parameter_sent'] else {}
        protocol = endpoint.get('protocol', 'dashscope_multimodal')
        # Keep old chat profiles distinct too. Endpoint validation still rejects
        # short-audio chat models that cannot supply usable timestamps.
        if protocol in {'dashscope_multimodal', 'openai_transcription', 'azure_transcription'} or (
                protocol == 'openai_chat' and str(endpoint.get('model')).startswith('qwen3-asr')):
            from ..recognition.asr import effective_qwen_hotwords
            text = effective_qwen_hotwords(protocol)
            if text:
                signature['prompt_hotwords'] = hashlib.sha256(text.encode('utf8')).hexdigest()
        return signature
    hints = cloud_request_hints(endpoint, settings, requested_language)
    keep = {k: hints.get(k) for k in ('filetrans_language', 'mosi_keyterms', 'mosi_diarize', 'azure_phrases') if k in hints}
    if endpoint.get('model') == MAI_TRANSCRIBE_2 and endpoint.get('protocol') == 'openrouter_verbose_json':
        # Results from before 2026-10-25 were asked with an ignored style option.
        keep['mai_request'] = 'enhanced-mode-style-v1'
    elif mai:
        # Same audio through another channel or model is a different request.
        keep['mai_request'] = f"{endpoint.get('protocol')}:{endpoint.get('model')}:v1"
    if uses_fast_requests(endpoint):
        keep['mai_request_ranges'] = REQUEST_VERSION
    if mai and (limit := speaker_limit(expected_speakers)) is not None:
        keep['mai_max_speakers'] = limit
    return {'api_hints_v1': hashlib.sha256(json.dumps(keep, ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()}


def transcribe(audio_path,chunks,*,publish_primary=False,cache_root=None,storage_credentials=None,prepared_source=None):
    import numpy as np
    from ..recognition import asr
    from ..recognition.cache import record_run_event
    from .llm_config import qwen_asr_endpoint_from_settings, validate_qwen_asr_endpoint
    from ..recognition.run_context import get_runtime_context
    context=get_runtime_context()
    settings=context.asr_settings_snapshot or asr._legacy_runtime_value('RUNTIME_SETTINGS',asr.RUNTIME_SETTINGS)
    endpoint=dict(context.asr_endpoint_snapshot or qwen_asr_endpoint_from_settings(settings))
    validate_qwen_asr_endpoint(endpoint)
    endpoint['speaker_source']=context.speaker_source or 'single'
    from ..recognition.language_guard import settings_policy
    language_guard = settings_policy(settings, context.requested_language)
    if language_guard['language'] != 'auto':
        endpoint.update(requested_language=language_guard['language'], strict_language=language_guard['strict'])
    from .qwen31_asr import is_filetrans_model
    from .mosi_asr import MODEL as MOSI_MODEL
    if context.language_guard_repair:
        # A repair owns only this audio window and its original language.
        endpoint['language_guard_repair'] = True
        endpoint['speaker_source'] = 'single'
        endpoint.pop('keep_dialect', None)
        if is_filetrans_model(endpoint['model']):
            from .qwen31_asr import filetrans_hints_for_model
            endpoint.update(filetrans_hints_for_model(endpoint['model'], (), language=context.requested_language))
    else:
        from .mai_transcribe import is_mai_endpoint, speaker_limit

        endpoint.update(cloud_request_hints(endpoint, settings, context.requested_language))
        if is_mai_endpoint(endpoint) and (limit := speaker_limit(getattr(context, 'expected_speakers', None))) is not None:
            endpoint['expected_speakers'] = limit
    from .asr_language_control import hints as language_hints,policy as language_policy
    endpoint.update(language_hints(endpoint,context.requested_language))
    control=language_policy(endpoint,context.requested_language)
    context.language_evidence['remote_language_control']=dict(control,phase='request_intent')
    context.language_decision['remote_language_control']=dict(control,phase='request_intent')
    record_run_event('asr_language_control',phase='request_intent',provider=endpoint.get('provider'),model=endpoint.get('model'),**control)
    policy = (context.recognition_snapshot or {}).get('language_recovery_policy') or {}
    if policy.get('force_cloud'):
        endpoint['asr_request_generation'] = context.job_id
        record_run_event('asr_cache_policy', operation='new_cloud_transcription',
            reason='explicit_user_range_retry', generation=context.job_id,
            aggregate_reuse=False, native_result_reuse=False, previous_responses_preserved=True)
    if endpoint.get('model') == MOSI_MODEL:
        from .mosi_asr import language_policy
        record_run_event('cloud_language_policy', provider=endpoint.get('provider'),
                         **language_policy(context.requested_language))
    if endpoint.get('hint_counts'):
        record_run_event('cloud_request_hints', model=endpoint['model'], **endpoint['hint_counts'],
                         language=endpoint.get('filetrans_language') or '')
    from .cloud_asr_jobs import FLASH_MODELS, SPARK, worker_timeout
    from .recording_catalog import SERVICES
    native_job=endpoint.get('protocol') in SERVICES or endpoint['model'] in FLASH_MODELS | {SPARK,MOSI_MODEL} or is_filetrans_model(endpoint['model'])
    # Cloud recognition never needs the local model runtime (PyTorch etc.):
    # the packaged app runs the worker with its own executable.
    from .cloud_api_worker import cloud_worker_command, remote_cancel_receipt
    command=cloud_worker_command()
    rows={row['id']:row for row in context.asr_provisional_cues}
    uploads=set()
    prompts=[]
    def own_words(found):
        from ..recognition.prompt_echo import without_prompt
        echoed=0
        for prompt in prompts:
            found,more=without_prompt(found,prompt)
            echoed+=more
        return found,echoed
    def forward(event):
        kind,payload=event['kind'],event['payload']
        if kind=='remote_submission_intent':uploads.add(payload.get('client_request_id'))
        if remote_cancel_receipt(event):
            record_run_event(kind, **payload)
            return
        asr._raise_if_queue_cancelled()
        if kind == 'asr_shard_ready' and payload.get('rows'):
            # A long film is grouped from these before the whole answer is here.
            payload=dict(payload,rows=own_words(payload['rows'])[0])
        if kind == 'asr_shard_ready' and publish_primary and callable(context.primary_ready_callback):
            context.primary_ready_callback(payload)
            record_run_event(kind, **{key:value for key,value in payload.items() if key != 'rows'})
            return
        if kind=='cue_delta' and payload.get('cues'):
            payload=dict(payload,cues=own_words(payload['cues'])[0])
        if kind=='cue_delta' and publish_primary:
            context.asr_manifest_key=payload['manifest_key']
            rows.update((row['id'],row) for row in payload['cues'])
            context.asr_provisional_cues=sorted(rows.values(),key=lambda r:(r['start_ms'],r['id']))
        record_run_event(kind,**payload)
    with tempfile.TemporaryDirectory(prefix='2byte-api-') as directory:
        root=Path(directory);array=root/'audio.npy';output=root/'output.json'
        manifest=[];offset=0
        if prepared_source is not None:
            array=Path('unused-prepared-source.npy');shape=int(prepared_source['expected_samples'])
        elif native_job and len(chunks)==1:
            from ..recognition.alignment_audio import prepare_audio
            spec=prepare_audio(chunks[0]['audio'][0],root,check=asr._raise_if_queue_cancelled)
            array=Path(spec['path'])
            manifest=[dict(offset=0,samples=spec['samples'],start=chunks[0]['start'],end=chunks[0]['end'])]
            shape=spec['samples']
        else:
            shape=sum(len(c['audio'][0]) for c in chunks)
            audio=np.lib.format.open_memmap(array,mode='w+',dtype='float32',shape=(shape,))
            for chunk in chunks:
                asr._raise_if_queue_cancelled()
                size=len(chunk['audio'][0]);audio[offset:offset+size]=chunk['audio'][0]
                manifest.append(dict(offset=offset,samples=size,start=chunk['start'],end=chunk['end']))
                offset+=size
            audio.flush();del audio
        from .llm_config import read_oss_credentials
        if storage_credentials is None:
            storage_credentials = read_oss_credentials() if endpoint.get('protocol') == 'seed_standard' or is_filetrans_model(endpoint['model']) else ()
        request=dict(source_path=str(audio_path),audio_array=str(array),output=str(output),chunks=manifest,
            endpoint=endpoint,context='' if context.language_guard_repair or endpoint.get('protocol') in SERVICES else asr.build_qwen_asr_context(audio_path),settings=settings,
            native_job=native_job,speaker_source=endpoint['speaker_source'],
            cancel_file=str(root/'cancel'),
            job_id=context.job_id,requested_language=context.requested_language,
            stream_ready_rows=bool(publish_primary and callable(context.primary_ready_callback) and
                                   getattr(context.long_pipeline,'recording_mode',False)),
            publish_primary=publish_primary,workers=max(1,min(6,int(asr.CLOUD_BATCH_WORKERS))))
        if prepared_source is not None:request['prepared_source']=prepared_source
        from ..recognition.film_cache import earlier_wordings
        # An answer from before the film was renamed may repeat the prompt of that time.
        film=asr.media_cache_context(audio_path) if request['context'] and Path(audio_path).is_file() else None
        prompts[:]=[request['context'],*earlier_wordings(request['context'],film)]
        from .qwen4_asr import own_context
        prompts+=own_context(endpoint)
        if storage_credentials: request['storage_credentials'] = storage_credentials
        # Set only for one run after the user confirmed resubmission (retry dialog).
        if (settings or {}).get('models', {}).get('cloud_resubmit_confirmed') is True:
            request['restart_terminal'] = True
        # Set only for one run after the user chose 切成小段再交 MOSI (2026-10-24).
        if (settings or {}).get('models', {}).get('mosi_resplit_blocked') is True:
            request['resplit_blocked'] = True
        if cache_root: request['cache_root'] = str(cache_root)
        record_run_event('asr_wait',backend='api',state='connecting',total_batches=len(chunks),
            message='上传音频并等待云端转写；本地独立证据可同时运行')
        record_run_event('cloud_worker_launch',launcher='frozen_app' if command[1:2]==['--asr-api-worker'] else 'app_interpreter',
            runtime=str(command[0]))
        payload=asr._run_isolated_asr_worker(command,str(output),model_id='PRIMARY_API',
            audio_input=str(audio_path),model_path='',entrypoint='asr_api_worker.py',
            input_text=json.dumps(request,ensure_ascii=False),event_handler=forward,
            timeout_seconds=worker_timeout(endpoint['model'],shape),
            cancel_handler=lambda:(root/'cancel').write_text('local cancellation requested','utf8'))
        rows,echoed=own_words(payload['results'])
        if echoed:
            record_run_event('qwen_prompt_echo',backend='api',provider=endpoint.get('provider'),
                model=endpoint['model'],rows_left_out=echoed)
        if endpoint['model']==MOSI_MODEL and publish_primary and rows and not uploads:
            # 2026-12-21 (user: 「看着没有缓存」): the step looks the same when every
            # request was finished or already with MOSI, so say it was not sent again.
            record_run_event('cloud_transcript_reused',provider=endpoint.get('provider'),model=endpoint['model'])
            print('   [缓存命中] 沿用上次的云端转写，没有重新上传，不会重复计费。')
        blocked=[dict(row['cloud_gap'],start=row['start'],end=row['end']) for row in rows if row.get('cloud_gap')]
        if blocked:
            # Ranges the provider's content review stopped (2026-10-24). The
            # primary transcript keeps them as markers for the local fill;
            # review evidence simply has nothing there.
            record_run_event('cloud_asr_blocked',role='primary' if publish_primary else 'review',requests=blocked)
            if not publish_primary:
                rows=[row for row in rows if not row.get('cloud_gap')]
        return rows
