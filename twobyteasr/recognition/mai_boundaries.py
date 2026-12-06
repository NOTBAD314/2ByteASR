"""Conservative, local review of implausibly short MAI caption intervals."""
from collections import defaultdict
import re

_CJK = re.compile(r"[㐀-䶿一-鿿ぁ-ヿ가-힣]")


def compressed_jobs(cues, duration, language):
    from bisect import bisect_left
    from ..subtitle_rules.display_continuity import display_boundary_reason
    ordered=sorted(cues,key=lambda c:c.start)
    starts=[c.start for c in ordered]
    jobs = []
    for cue in ordered:
        count = len(_CJK.findall(cue.text))
        if count<4 or cue.timing_locked or any(display_boundary_reason(cue,edge,getattr(cue,'display_timing_receipt',{}))
                                                for edge in ('start','end')): continue
        per_char=(cue.end-cue.start)*1000/count
        pos=bisect_left(starts,cue.end-.015)
        adjacent=any(c is not cue and c.speaker!=cue.speaker for c in ordered[pos:bisect_left(starts,cue.end+.040)])
        parts=(getattr(cue,'acoustic_word_spans',{}) or {}).get('pieces') or ()
        truncated=any(float(p.get('end_ms') or 0)>cue.end*1000+40 for p in parts)
        if per_char>=65 and not (per_char<100 and adjacent and truncated): continue
        jobs.append(dict(id=str(cue.cue_id), text=cue.text, language=language,
            parent_ids=list(dict.fromkeys(str(s['source_id']) for s in getattr(cue,'source_spans',()) if 'source_id' in s)),
            window_start_ms=max(0,round(cue.start*1000)-100),
            window_end_ms=min(round(duration*1000),round(cue.start*1000)+min(4000,count*240)+180)))
    return jobs


def repair_compressed(cues, audio, duration, legacy, context):
    from .asr import resolve_qwen_aligner_local_source, run_qwen_aligner_worker, aligner_tokens
    from .service import CancelledError
    jobs = compressed_jobs(cues,duration,getattr(context,'task_language',None) or 'zh')
    if not jobs: return
    tokens = defaultdict(list)
    reason = 'aligner_unavailable'
    if audio is not None and resolve_qwen_aligner_local_source():
        try:
            payload = run_qwen_aligner_worker(audio,jobs,engine='qwen3')
            for token in aligner_tokens(payload):
                tokens[token['alignment_job']].append(token)
            reason = 'insufficient_acoustic_evidence'
        except CancelledError:
            raise
        except (RuntimeError, ValueError, OSError) as exc:
            reason = 'aligner_failed_'+type(exc).__name__
    lookup = {str(c.cue_id):c for c in cues}
    for job in jobs:
        cue = lookup[job['id']]
        parts = tokens[job['id']]
        old = [cue.start,cue.end]
        status = reason
        if (parts and ''.join(ch for p in parts for ch in p['text'] if ch.isalnum()) == ''.join(ch for ch in cue.text if ch.isalnum())
                and all(p.get('confidence',0) >= .70 for p in parts)):
            a,b = parts[0]['start'],parts[-1]['end']
            if any(c is not cue and c.start < b and c.end > a for c in cues):
                status = 'overlap_unresolved'
            elif (abs(a-cue.start)<=.12 and b>cue.end and (b-a)*1000 >= 65*len(_CJK.findall(cue.text))
                    and job['window_start_ms']<=a*1000 < b*1000<=job['window_end_ms']):
                cue.start,cue.end = a,b
                cue.start_timing_basis = cue.end_timing_basis = 'aligner_words'
                status = 'locally_aligned'
        if status != 'locally_aligned':
            legacy.add_review_item(cue.start,'MAI 边界过短',f'字幕 {cue.cue_id} 的字时长异常，需试听确认。有重叠或证据不足时保留原边界。',
                                   priority=3,severity='warning',cue_id=cue.cue_id,reason=status)
        record=dict(cue_id=cue.cue_id,before=old,after=[cue.start,cue.end],result=status,
                    window_ms=[job['window_start_ms'],job['window_end_ms']],aligned_pieces=len(parts),
                    minimum_confidence=min((p.get('confidence',0) for p in parts),default=None))
        context.speaker_recovery.setdefault('mai_boundary_review',[]).append(record)
        legacy.record_run_event('mai_boundary_review',**record)
