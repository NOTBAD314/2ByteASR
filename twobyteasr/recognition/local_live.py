"""Offline Paraformer producer for an opted-in Studio timeline."""
from __future__ import annotations

import hashlib
import json

from ..storage.atomic_files import write_text_atomic
from .task_journal import digest


def eligibility(*, enabled, seconds, language, primary, timeline, review,
                purpose='final', output='original', ranged=False,
                term_search=False, recovery=False, separate_tracks=False):
    """Return the local producer decision and a user-facing explanation."""
    if recovery:
        return False, '语言恢复需要完整结果'
    if ranged:
        return False, '仅支持整片，不支持范围识别'
    if separate_tracks:
        return False, '分轨识别不能接入整片分片'
    if purpose != 'final':
        return False, '分析任务不生成正式字幕'
    if output != 'original':
        return False, '请只输出原文'
    if not enabled:
        return False, '未勾选边识别边剪辑'
    if primary != 'paraformer':
        return False, '本机分片仅支持 Paraformer'
    if language != 'zh':
        return False, '请明确选择中文'
    if not seconds or not seconds >= 1500:
        return False, '整片需至少 25 分钟' if seconds else '尚未确认整片时长'
    if timeline != 'off':
        return False, '请关闭额外时间轴模型'
    if review != 'off':
        return False, '请关闭文字复核'
    if term_search:
        return False, '术语搜索需要完整结果'
    return True, '分片就绪后即可剪辑'


def admitted(context, legacy, seconds):
    snapshot = getattr(context, "recognition_snapshot", None) or {}
    if not snapshot.get("live_edit"):
        return False
    return eligibility(
        enabled=snapshot.get('live_edit', False), seconds=seconds,
        language=context.requested_language, purpose=context.recognition_purpose,
        primary=legacy.PRIMARY_ASR_BACKEND, timeline=legacy.FIRERED_ASR_BACKEND,
        review=legacy.QWEN_ASR_BACKEND, term_search=context.enable_term_search,
        output=snapshot.get('subtitle_output', 'original'),
        ranged=bool(snapshot.get('recognition_range_ms') or snapshot.get('requested_range_ms')
                    or snapshot.get('replace_policy') == 'replace_range'),
        recovery=bool(snapshot.get('language_recovery_policy')),
        separate_tracks=bool(snapshot.get('audio_lanes')),
    )[0]


def windows(audio, rate):
    """Disjoint PCM ownership. Prefer the quietest 200 ms near a nominal cut."""
    import numpy as np
    start = 0
    while len(audio)-start > 32*rate:
        lo = start+26*rate
        size = rate//5
        spans = np.asarray(audio[lo:lo+4*rate]).reshape(-1,size)
        quiet = int(np.argmin(np.mean(spans.astype('float64')**2,axis=1)))
        end = lo+quiet*size+size//2
        yield start,end
        start=end
    if start<len(audio):
        yield start,len(audio)


def transcribe(graph):
    from .asr import transcribe_paraformer_timeline
    from .paraformer_pause import primary_rows
    rate = graph.legacy.AUDIO_SAMPLE_RATE
    plan = list(windows(graph.audio,rate))
    graph.local_windows = [(round(lo*1000/rate),round(hi*1000/rate)) for lo,hi in plan]
    root = graph.root/'local-primary'
    root.mkdir(parents=True,exist_ok=True)
    all_rows = []
    for i,(lo,hi) in enumerate(plan):
        graph._check()
        pcm = graph.audio[lo:hi]
        identity = digest(['paraformer-cif-v2',graph.cache_context['identity'],lo,hi,rate,
                           hashlib.sha256(pcm.tobytes()).hexdigest()])
        path = root/f'{i:04}-{identity}.json'
        rows = None
        if path.is_file() and not graph.context.force_refresh_api_cache:
            try:
                row = json.loads(path.read_text(encoding='utf8'))
                if row['checksum']==digest([identity,row['rows']]):
                    rows=row['rows']
            except (ValueError,KeyError,TypeError,OSError):
                pass
        reused = rows is not None
        if not reused:
            tokens = transcribe_paraformer_timeline(pcm,force=True)
            graph._check()
            regions = [r for r in graph.speech_regions if r['end'] > lo/rate and r['start'] < hi/rate]
            rows = primary_rows(pcm, tokens, rate, regions, sample_offset=lo)
            graph._check()
            write_text_atomic(path,json.dumps(dict(rows=rows,checksum=digest([identity,rows])),ensure_ascii=False))
        graph._check()
        graph.legacy.record_run_event('local_primary_window',request_index=i,request_total=len(plan),
            start_sample=lo,end_sample=hi,reused=reused,cue_count=len(rows),backend='paraformer')
        graph.context.primary_ready_callback(dict(request_index=i,request_total=len(plan),rows=rows))
        all_rows.extend(rows)
    return all_rows


def bounded_rows(rows, span):
    """Keep presentation tails inside their own PCM window, never trim a live edit."""
    lo,hi=span
    bounded=[]
    for start,end,*body in rows:
        start,end=max(lo,start),min(hi,end)
        if end<=start:
            raise ValueError('字幕在所属音频窗之外')
        bounded.append([start,end,*body])
    return bounded

