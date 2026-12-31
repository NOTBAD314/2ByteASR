"""One bounded, synchronous Fun-ASR-Flash recording request.

https://help.aliyun.com/zh/model-studio/fun-asr-flash-recorded-speech-recognition-http-api
https://help.aliyun.com/zh/model-studio/fun-asr-flash
A per-chunk journal is flushed before the single billable POST. There is no
remote task to poll and a missing response is not permission to resubmit.
"""
from __future__ import annotations

import base64
from decimal import Decimal
from io import BytesIO
import time
import re
from urllib.parse import urlsplit
import wave

from ..recognition.asr_request_budget import RequestBudget, SubmissionUncertain
from . import api_usage, cloud_http_post, response_json
from .dashscope_service import explain, is_token_plan_key
from .recorded_job import RecordedJob, refusal
from .provider_stream import sse_data, retry_after_seconds
from .qwen31_asr import ASRProtocolError, SentenceRevisions, filetrans_hints, seconds

MODEL = 'fun-asr-flash-2026-06-15'
LANGUAGES = frozenset('zh en ja ko vi th id ms tl hi ar fr de es pt ru it nl sv da fi no el pl cs hu ro bg hr sk'.split())
PATH = '/api/v1/services/aigc/multimodal-generation/generation'
_HOSTS = {'cn-beijing': 'dashscope.aliyuncs.com', 'ap-southeast-1': 'dashscope-intl.aliyuncs.com'}
RATES_CNY = {'cn-beijing': Decimal('0.00022'), 'ap-southeast-1': Decimal('0.00026')}
_WORKSPACE = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'


def endpoint_url(base_url='', region='', workspace_id=''):
    """Derive the Flash path only on the configured official origin."""
    if base_url:
        parsed = urlsplit(base_url)
        if parsed.scheme != 'https' or parsed.query or parsed.fragment:
            raise ASRProtocolError('Fun-ASR-Flash 需要百炼 HTTPS 地址。', 'configuration_error')
        for code, host in _HOSTS.items():
            if (parsed.netloc == host or re.fullmatch(
                    _WORKSPACE + re.escape('.' + code + '.maas.aliyuncs.com'), parsed.netloc)):
                if (region and region != code) or (workspace_id and not parsed.netloc.startswith(workspace_id + '.')):
                    break
                return 'https://' + parsed.netloc + PATH, code
        raise ASRProtocolError('Fun-ASR-Flash 只支持百炼北京或新加坡的对应工作空间。', 'configuration_error')
    region = region or 'cn-beijing'
    if region not in _HOSTS or workspace_id and not re.fullmatch(_WORKSPACE, workspace_id):
        raise ASRProtocolError('百炼地域或工作空间无效。', 'configuration_error')
    host = f'{workspace_id}.{region}.maas.aliyuncs.com' if workspace_id else _HOSTS[region]
    return 'https://' + host + PATH, region


def _request(language, terms, options):
    parameters = {'format': 'wav', 'sample_rate': '16000'}
    if language and language != 'auto':
        if language not in LANGUAGES:
            raise ASRProtocolError('Fun-ASR-Flash 不支持所选语言。', 'configuration_error')
        parameters['language_hints'] = [language]
    if options.get('vocabulary_id'):
        if options.get('vocabulary_model') != MODEL:
            raise ASRProtocolError('预编译词表未绑定当前 Fun-ASR-Flash 版本。', 'vocabulary_model_mismatch')
        parameters['vocabulary_id'] = options['vocabulary_id']
    hints = filetrans_hints(terms or ())
    messages = []
    context = options.get('context') or []
    for text in ([context] if isinstance(context, str) else context):
        if not isinstance(text, str) or not 0 < len(text) <= 400:
            raise ASRProtocolError('每轮上下文需要 1 至 400 个字符。', 'input_limit')
        messages.append({'role': 'user', 'content': [{'type': 'input_text', 'text': text}]})
    messages.extend(hints['filetrans_context'])
    if len(messages) > 5:
        raise ASRProtocolError('上下文和术语合计不能超过 5 轮。', 'input_limit')
    counts = hints['hint_counts']
    return (dict(model=MODEL, input={'messages': messages}, parameters=parameters),
            dict(context_terms=counts['context_terms'],
                 omitted_terms=counts['context_omitted_terms'] + counts['vocabulary_dropped']))


def _consume(revisions, packet):
    output = packet.get('output', {})
    # Live recording responses can mirror the sentence outside output.
    # Do not consume a mirrored hypothesis twice or mutate the saved packet.
    frame = output.get('output', output)
    if not isinstance(frame, dict):
        raise ASRProtocolError('Fun-ASR-Flash 响应缺少有效输出。')
    frame = dict(frame)
    if 'sentence' not in frame and 'sentences' not in frame and 'sentence' in packet:
        frame['sentence'] = packet['sentence']
    if 'text' not in frame:
        frame['text'] = output.get('text', packet.get('text'))
    row = frame.get('sentence')
    if isinstance(row, dict) and revisions.sentences:
        # Even finalized SSE packets can be successive full-prefix revisions
        # with increasing sentence_id. The latest full transcript owns timing
        # only when this row spans every earlier hypothesis on that channel.
        if (row.get('sentence_end') is True and row.get('text') == frame.get('text')
                and row.get('text') and all(
                    earlier.get('channel_id', 0) == row.get('channel_id', 0)
                    and earlier.get('begin_time') == row.get('begin_time')
                    and (earlier.get('end_time') or 0) <= (row.get('end_time') or 0)
                    for earlier in revisions.sentences.values())):
            revisions = SentenceRevisions(model=MODEL)
    revisions.consume({'output': frame})
    return revisions


def _word_runs(revisions, duration):
    """Attach an untimed token to an adjacent measured run, never invent a time.

    Keep the original packet and identify the exact rejected token separately
    so a merged run cannot be counted as a new native timing observation.
    """
    issues = []
    for row in revisions.sentences.values():
        start = seconds(row.get('begin_time'))
        end = min(duration, seconds(row.get('end_time')))
        runs = []
        prefix = ''
        for i, word in enumerate(row.get('words') or []):
            if not isinstance(word, dict) or not isinstance(word.get('text'), str):
                raise ASRProtocolError('Fun-ASR-Flash 词字段无效。')
            text = word['text'] + (word.get('punctuation') or '')
            try:
                a, b = seconds(word.get('begin_time')), seconds(word.get('end_time'))
                valid = start <= a < b <= end and (not runs or a >= runs[-1]['begin_time'] / 1000)
            except ASRProtocolError:
                valid = False
            if not valid or word.get('fixed') is False or not text.strip():
                issues.append(dict(sentence_id=row['sentence_id'], word_index=i,
                                   reason='unstable' if word.get('fixed') is False else 'invalid'))
                if runs:
                    runs[-1]['text'] += text
                else:
                    prefix += text
                continue
            runs.append(dict(word, text=prefix + text, punctuation=''))
            prefix = ''
        row['words'] = runs
    return issues


def _parse(response, duration, check, key):
    # cloud_http_post returns buffered bytes, not Content-Type.
    body = response.content
    if not body or len(body) > 32 * 1024 * 1024:
        raise ASRProtocolError('Fun-ASR-Flash 响应异常。')
    stream = not body.lstrip().startswith(b'{')
    data = sse_data(response.iter_content(65536), {}) if stream else [body]
    revisions = SentenceRevisions(model=MODEL)
    packets = []
    usage = None
    for item in data:
        check()
        if item == '[DONE]':
            break
        packet = response_json.loads(item)
        if not isinstance(packet, dict) or packet.get('code') not in (None, '', 200, '200'):
            raise ASRProtocolError('Fun-ASR-Flash 服务未返回有效转写。')
        if packet.get('model', MODEL) != MODEL:
            raise ASRProtocolError('Fun-ASR-Flash 返回版本不符。', 'model_mismatch')
        output = packet.get('output', {})
        if not isinstance(output, dict) or output.get('model', MODEL) != MODEL:
            raise ASRProtocolError('Fun-ASR-Flash 输出无效或版本不符。')
        nested = output.get('output')
        if isinstance(nested, dict) and nested.get('model', MODEL) != MODEL:
            raise ASRProtocolError('Fun-ASR-Flash 返回版本不符。', 'model_mismatch')
        if key in str(packet) or re.search(r'https?://[^\s]+?\?', str(packet), re.I):
            raise ASRProtocolError('Fun-ASR-Flash 响应异常。')
        revisions = _consume(revisions, packet)
        packets.append(packet)
        if isinstance(packet.get('usage'), dict):
            usage = packet['usage']
    if not revisions.sentences and revisions.full_text is None:
        raise ASRProtocolError('Fun-ASR-Flash 缺少转写字段。')
    # The HTTP API documents sentence_end, not a stream-level [DONE].
    # Never finalize the last hypothesis on a truncated transport.
    if any(row.get('sentence_end') is not True for row in revisions.sentences.values()):
        raise ASRProtocolError('Fun-ASR-Flash 仍有未完成句子。', 'incomplete_result')
    issues = _word_runs(revisions, duration)
    result = revisions.result(duration)
    if any(not 0 <= segment['start'] < segment['end'] <= duration for segment in result['segments']):
        raise ASRProtocolError('Fun-ASR-Flash 句时间越界。')
    words = []
    for word in result['words']:
        if not 0 <= word['start'] < word['end'] <= duration or (words and word['start'] < words[-1]['start']):
            words = []
            break
        words.append(dict(start=word['start'], end=word['end'], text=word['word']))
    segments = [dict(start=s['start'], end=s['end'], text=s['text'],
                     timestamp_source='request_bounds_coarse' if s['timestamp_source'] == 'request_bounds_coarse'
                     else 'fun_flash_native_sentence') for s in result['segments']]
    granularity = result['timing_granularity']
    if not words and granularity == 'word':
        granularity = 'sentence'
    return dict(text=result['text'], words=words, segments=segments, events=[], usage=usage,
                raw=packets if stream else packets[0], timing_granularity=granularity,
                word_timing_issues=issues)


def transcribe(*, wav, key, language, terms, speakers, checkpoint, cancel, **options):
    """Return segment-relative seconds. Journal the complete result including the original frames."""
    if cancel and cancel():
        raise InterruptedError('已取消本地等待。')
    if options.get('model', MODEL) != MODEL:
        raise ASRProtocolError('Fun-ASR-Flash 需要指定的快照版本。', 'configuration_error')
    if speakers:
        raise ASRProtocolError('Fun-ASR-Flash 不支持原生说话人分离。', 'configuration_error')
    if not isinstance(key, str) or not key.strip() or is_token_plan_key(key):
        raise ASRProtocolError('请填写百炼按量 API Key。', 'configuration_error')
    url, region = endpoint_url(options.get('url') or options.get('base_url'),
                               options.get('region'), options.get('workspace_id'))
    body, counts = _request(language, terms, options)
    timeout = min(245, float(options.get('timeout', 245)))
    with RecordedJob(MODEL, wav, key, [url, body], checkpoint, cancel, timeout) as job:
        if job.done:
            return dict(job.done, was_cached=True)
        if job.state.get('submitted'):
            raise SubmissionUncertain('该段已提交但未收到可核验结果，请先核查百炼用量。')
        with wave.open(BytesIO(job.audio), 'rb') as audio:
            duration = audio.getnframes() / audio.getframerate()
            if not 0 < duration <= 300 or len(job.audio) > 10_000_000:
                raise ASRProtocolError('单段 WAV 须在 5 分钟内。', 'input_limit')
            if len(audio.readframes(audio.getnframes())) != audio.getnframes() * 2:
                raise ASRProtocolError('WAV 音频不完整。', 'input_limit')
        data = 'data:audio/wav;base64,' + base64.b64encode(job.audio).decode('ascii')
        body['input']['messages'].append(
            {'role': 'user', 'content': [{'type': 'input_audio', 'input_audio': {'data': data}}]})
        job.check()
        result = _send(job, url, region, duration, body, counts, options)
        job.save(done=result)
        return dict(result, was_cached=False)


def _send(job, url, region, duration, body, counts, options):
    key, check = job.key, job.check
    headers = {'Authorization': 'Bearer ' + key, 'X-DashScope-SSE': 'enable' if duration >= 60 else 'disable'}
    budget = RequestBudget(seconds=job.deadline - time.monotonic(), posts=1)
    usage = None
    cost = {'known': False}
    check()
    job.save(submitted=True)
    try:
        with cloud_http_post.post(url, budget=budget, check=check, timeout=budget.timeout((65, 180)),
                                  headers=headers, json=body) as reply:
            if reply.status_code != 200:
                status = reply.status_code
                category = 'authentication' if status in (401, 403) else f'http_{status}'
                if status >= 500:
                    category = 'submission_uncertain'
                code, message, _trace = refusal(reply.headers, reply.content[:16384], key)
                said = '：'.join(v for v in (code, message) if v)
                error = ASRProtocolError(f'Fun-ASR-Flash HTTP {status}' + (f'（{said}）' if said else ''), category)
                error.definite_rejection = 400 <= status < 500 and status != 408
                if error.definite_rejection:
                    problem = explain(status, dict(code=code, message=message), model=MODEL, host=urlsplit(url).hostname,
                                      region_label={'cn-beijing': '华北2（北京）', 'ap-southeast-1': '新加坡'}[region])
                    error.problem = problem if problem.category != 'unknown' else None
                error.retryable = status == 429
                error.retry_after = retry_after_seconds(reply.headers.get('Retry-After'))
                if error.definite_rejection:
                    job.save(submitted=False, rejection=status)
                raise error
            result = _parse(reply, duration, check, key)
            usage = result['usage']
            seconds = (api_usage.normalize_usage(usage) or {}).get('audio_seconds')
            if seconds is not None:
                estimate = str(RATES_CNY[region] * Decimal(str(seconds)))
                cost = dict(known=True, currency='CNY', low=estimate, high=estimate)
            return dict(result, hint_counts=counts, estimated_cost=cost)
    except (InterruptedError, ASRProtocolError):
        raise
    except Exception:
        if job.cancel and job.cancel():
            raise InterruptedError('已取消本地等待。') from None
        raise SubmissionUncertain('Fun-ASR-Flash 请求未取得可核验的结果，请先核对用量。') from None
    finally:
        if options.get('record_usage', True):
            api_usage.record_api_call(stage='asr', provider='fun_flash', model=MODEL,
                                      usage=usage, estimated_cost=cost, request_mode='dashscope_flash')
