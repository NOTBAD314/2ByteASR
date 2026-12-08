"""Select AED evidence windows on the original PCM clock. No text is mutated."""
from bisect import bisect_right
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class ReviewPlan:
    mode: str
    reason: str
    windows: tuple = ()
    gaps: tuple = ()


def requested(settings,primary,timeline):
    return (primary=='api' and timeline=='local'
            and ((settings or {}).get('switches') or {}).get('firered_full_pass_for_api',False) is False)


def provider_word_clock_expected(endpoint):
    """False when the online model is known to return sentence times only.

    2026-12-07 (13-minute report, MOSS Pro): the gap-only review needs the
    primary's word times, so FireRed waited 103 s for the answer and then ran
    the full pass anyway (``missing_provider_word_clock``). For such a model the
    outcome is known before the request, and FireRed starts beside it.
    """
    model=str((endpoint or {}).get('model') or '')
    if not model:return True
    from ..providers.api_setup_catalog import ASR_GUIDES
    return not any(choice.model==model and choice.timestamps=='segment'
                   for guide in ASR_GUIDES for choice in guide.models)


def merge(intervals,join=0.):
    out=[]
    for a,b in sorted(intervals):
        if out and a<=out[-1][1]+join:out[-1]=(out[-1][0],max(out[-1][1],b))
        else:out.append((a,b))
    return out


def _interval(row,duration):
    try:a,b=float(row['start']),float(row['end'])
    except (ValueError,TypeError,KeyError):return None
    if math.isfinite(a) and math.isfinite(b) and 0<=a<b and a<duration:return a,min(b,duration)


def trusted_vad(regions,duration):
    meta=getattr(regions,'execution',{}) or {}
    try:start,end=float(meta.get('start',0)),float(meta.get('end',0))
    except (ValueError,TypeError):return False
    if regions and not any(r.get('detector')=='firered_vad' and not r.get('processing_only')
                           and _interval(r,duration) is not None for r in regions):return False
    return (meta.get('actual_backend')=='firered_vad' and meta.get('status') in ('complete','no_speech')
            and not meta.get('degraded') and math.isfinite(start) and math.isfinite(end) and start<=.01 and end>=duration-.1)


def silent_window(samples,has_vad_speech,verified):
    import numpy as np
    peak=float(np.max(np.abs(samples)))
    if peak<.5/32767:return True
    # Preserve independent evidence for audible windows even if VAD missed
    # a quiet or overlapping voice. A negative detector alone is not silence.
    return verified and not has_vad_speech and peak<.001 and float(np.mean(samples*samples))<1e-8


def full_grid(duration,window=38.,step=36.):
    a=0.
    while a<duration-.01:
        b=min(duration,a+window)
        yield a,b
        if b>=duration-.01:break
        a+=step


def plan_review(settings,primary,timeline,rows,regions,duration):
    if not requested(settings,primary,timeline):return ReviewPlan('full','default_or_local_timeline')
    if not trusted_vad(regions,duration):return ReviewPlan('full','missing_complete_firered_vad')
    covered=[];measured=False
    for row in rows:
        if not isinstance(row,dict):continue
        bounds=_interval(row,duration)
        if bounds is None or row.get('timing_precision') in ('estimated','segment','sentence'):continue
        source=row.get('provider_source') or {}
        if not isinstance(source,dict):source={}
        provided=source.get('valid_word_times') if source.get('time_domain','source_seconds')=='source_seconds' else ()
        words=provided or (row.get('tokens') if row.get('timing_precision') in ('word','token') else ())
        valid=[span for w in words or () if isinstance(w,dict) and str(w.get('text') or '').strip()
               and (span:=_interval(w,duration)) is not None and bounds[0]-.1<=span[0] and span[1]<=bounds[1]+.1]
        if not valid:continue
        measured=True
        conf=row.get('confidence') if source.get('confidence_available') is not False else None
        if conf is not None:
            try:conf=float(conf)
            except (ValueError,TypeError):continue
            if not math.isfinite(conf) or conf<.3:continue
        # Do not let a sentence envelope conceal a long internal hole. Allow
        # short inter-word pauses and bounded VAD endpoint padding.
        covered.extend(merge(valid,2.0))
    if not measured:return ReviewPlan('full','missing_provider_word_clock')
    from .speech_coverage import subtract,TOLERANCE,MIN_GAP
    speech=[span for row in regions if row.get('detector')=='firered_vad' and not row.get('processing_only')
            and row.get('confidence_bounds_verified') is not False
            and row.get('kind') not in ('silence','music','effect','non_speech')
            and (span:=_interval(row,duration)) is not None]
    gaps=subtract(speech,covered,tolerance=TOLERANCE,minimum=MIN_GAP)
    windows=[]
    for a,b in merge(((max(0,x-.60),min(duration,y+.60)) for x,y in gaps),.2):
        windows.extend((a+x,min(b,a+y)) for x,y in full_grid(b-a))
    return ReviewPlan('gap_only','measured_words_and_vad',tuple(windows),tuple(gaps))


def packed_windows(plan,rate=16000):
    """Pack sparse VAD pieces like a VAD speech cut, retaining exact sample maps."""
    if rate!=16000:raise ValueError('FireRed evidence requires 16 kHz source PCM')
    packs=[];parts=[];length=0
    ends=[b for _,b in plan.gaps]
    for index,(a,b) in enumerate(plan.windows):
        lo,hi=round(a*rate),round(b*rate)
        if parts and length+rate//2+hi-lo>38*rate:
            packs.append(parts);parts=[];length=0
        if parts:length+=rate//2
        prev=plan.windows[index-1] if index else None
        nxt=plan.windows[index+1] if index+1<len(plan.windows) else None
        left=(prev[1]+a)/2 if prev and prev[1]>a else a
        right=(b+nxt[0])/2 if nxt and nxt[0]<b else b
        targets=[]
        i=bisect_right(ends,left)
        while i<len(ends) and plan.gaps[i][0]<right:
            x,y=plan.gaps[i];targets.append((max(left,x),min(right,y)));i+=1
        parts.append(dict(segment_id=index+1,source_sample=lo,packed_sample=length,samples=hi-lo,targets=targets))
        length+=hi-lo
    if parts:packs.append(parts)
    return packs


def prepare_sparse(audio,plan,folder,rate=16000,check=None):
    import numpy as np
    import hashlib
    from pathlib import Path
    jobs=[]
    for i,parts in enumerate(packed_windows(plan,rate)):
        if check:check()
        last=parts[-1];pcm=np.zeros(last['packed_sample']+last['samples'],dtype='<f4')
        for part in parts:
            start,offset,size=part['source_sample'],part['packed_sample'],part['samples']
            pcm[offset:offset+size]=audio[start:start+size]
        path=Path(folder)/f'gap-{i+1}.npy'
        np.save(path,pcm,allow_pickle=False)
        digest=hashlib.sha256(memoryview(pcm)).hexdigest()
        jobs.append(dict(segment_id=i+1,path=str(path),offset=0.,duration=len(pcm)/rate,samples=len(pcm),
                         sample_rate=rate,pcm_sha256=digest,audio_sha256='pcm-f32:'+digest,piece_map=parts,
                         source_start=parts[0]['source_sample']/rate,source_end=(last['source_sample']+last['samples'])/rate))
    return jobs


def sparse_result(payload,jobs):
    """Only independently aligned, gap-owned tokens may return to source time."""
    from .asr_schema import normalize_firered_worker_result, ASR_RESULT_SCHEMA_VERSION
    rows={str(r['segment_id']):r for r in payload['results']}
    if set(rows)!={str(j['segment_id']) for j in jobs} or len(rows)!=len(payload['results']):
        raise ValueError('Incomplete sparse AED window identities')
    mapped=[];parts_jobs=[];dropped=0;unusable=[]
    for job in jobs:
        row=rows[str(job['segment_id'])]
        if (row.get('decode_stop') in ('degenerate','length_limit') or row.get('transcription_status')!='success' or row.get('timestamp_reliability')!='measured'
                or row.get('timestamp_geometry')!='validated' or row.get('timestamp_source')!='ctc_forced_alignment'):
            unusable.append(dict(segment_id=job['segment_id'],status=row.get('transcription_status'),alignment=row.get('alignment_status'),
                                 source_ranges=[target for p in job['piece_map'] for target in p['targets']]))
            continue
        buckets=[{} for _ in job['piece_map']]
        for token in row.get('timestamp',()):
            if token.get('text') in ('<sil>','<blank>',''):continue
            for part,bucket in zip(job['piece_map'],buckets):
                dt=part['packed_sample']/16000
                a,b=token['start']-dt,token['end']-dt
                if not 0<=a<b<=part['samples']/16000:continue
                centre=(a+b)/2+part['source_sample']/16000
                target=next((i for i,(lo,hi) in enumerate(part['targets']) if lo<=centre<hi),None)
                if target is not None:
                    bucket.setdefault(target,[]).append(dict(text=token['text'],start=a,end=b));break
            else:dropped+=1
        for part,bucket in zip(job['piece_map'],buckets):
            for target,tokens in sorted(bucket.items()):
                key=len(mapped)+1
                mapped.append(dict(segment_id=key,text=''.join(r['text'] for r in tokens),timestamp=tokens,
                    **{k:row[k] for k in ('transcription_status','timestamp_geometry','timestamp_source','timestamp_reliability','alignment_status','evidence_version')}))
                parts_jobs.append(dict(offset=part['source_sample']/16000,duration=part['samples']/16000,segment_id=key,
                                       pack_id=job['segment_id'],piece_id=part['segment_id'],target=part['targets'][target]))
    # Midpoint ownership of overlapping source pieces was already enforced
    # above. Normalize each separately so a missing neighbour cannot move it.
    segments=[]
    for row,job in zip(mapped,parts_jobs):
        for segment in normalize_firered_worker_result({'results':[row]},[job])['segments']:
            segment['gap_evidence']=dict(pack_id=job['pack_id'],piece_id=job['piece_id'],target=job['target'],clock='source_seconds')
            segments.append(segment)
    return dict(schema_version=ASR_RESULT_SCHEMA_VERSION,
                result_type='ASRResult',language='zh',segments=segments,
                metadata=dict(backend='firered',review_scope='gap_only',segment_count=len(segments),context_tokens_excluded=dropped,
                              unusable_windows=unusable,worker_completed=True),
                provenance=dict(producer='firered_aed_worker',normalization='sparse_ctc_source_clock'))
