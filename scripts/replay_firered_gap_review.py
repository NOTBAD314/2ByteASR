"""Offline MAI/VAD replay with isolated AED packs. Inputs are never opened for writing."""
import argparse,json,sys,time,subprocess
from pathlib import Path
from types import SimpleNamespace as NS


def main():
    p=argparse.ArgumentParser()
    for k in ('cache','model','out'):p.add_argument(k,type=Path)
    p.add_argument('--limit',type=int,default=210)
    p.add_argument('--check-production-worker',action='store_true')
    p.add_argument('--check-production-full',action='store_true')
    a=p.parse_args();out=a.out.resolve()
    if out.is_relative_to(a.cache.resolve()) or out.is_relative_to(a.model.resolve()):p.error('use a separate output directory')
    out.mkdir(parents=True,exist_ok=True)
    src=Path(__file__).resolve().parents[1];sys.path.insert(0,str(src))
    from twobyteasr.recognition.vad import decode
    from twobyteasr.recognition.firered_api_review import plan_review,prepare_sparse,sparse_result,full_grid
    from twobyteasr.recognition.asr_schema import flatten_segment_tokens
    from twobyteasr.recognition.speech_coverage import audit_primary
    import numpy as np
    cfg=dict(switches=dict(firered_full_pass_for_api=False))
    read=lambda n:json.loads((a.cache/n).read_bytes())['data']
    raw=read('primary_api.json');vad=decode(read('firered_vad.json'))
    audio=np.load(a.cache/'audio_16k.npy',mmap_mode='r',allow_pickle=False);seconds=len(audio)/16000
    plan=plan_review(cfg,'api','local',raw,vad,seconds)
    assert plan.mode=='gap_only'
    if a.check_production_worker or a.check_production_full:
        # Same production launcher, normalizer and event bridge as a queued task.
        from dataclasses import replace
        from twobyteasr.recognition import asr,resident_worker
        from twobyteasr.recognition.cache import record_run_event
        from twobyteasr.recognition.run_context import get_runtime_context
        from twobyteasr.recognition.firered_api_review import packed_windows
        parts=[p for pack in packed_windows(plan)[:3] for p in pack]
        windows=tuple((p['source_sample']/16000,(p['source_sample']+p['samples'])/16000) for p in parts)
        plan=replace(plan,windows=windows,gaps=tuple(g for g in plan.gaps if any(a<g[1] and b>g[0] for a,b in windows)))
        ctx=get_runtime_context()
        assert not ctx.media_path
        ctx.event_log_path=str(out/'worker-events.jsonl')
        if a.check_production_full:
            seconds=434.;audio=audio[:round(seconds*16000)]
        start=time.monotonic()
        try:
            value=asr._transcribe_firered_worker(audio,seconds,str(a.model.resolve()),speech_regions=vad,
                                                 review_plan=None if a.check_production_full else plan)
        finally:resident_worker.close_workers()
        report=dict(mode=value['metadata'].get('review_scope','full'),tokens=len(flatten_segment_tokens(value)),
                    worker_wall_s=time.monotonic()-start,windows=len(list(full_grid(seconds))) if a.check_production_full else len(packed_windows(plan)),
                    backend=value['metadata']['backend'])
        (out/'production.json').write_text(json.dumps(report),'utf8')
        assert report['tokens']>0
        return
    jobs=prepare_sparse(audio,plan,out)
    report=dict(duration=seconds,primary_rows=len(raw),vad_rows=len(vad),full=len(list(full_grid(seconds))),
                gaps=len(plan.gaps),pieces=len(plan.windows),windows=len(jobs),seconds=sum(j['duration'] for j in jobs),
                gap_seconds=sum(b-a for a,b in plan.gaps),source_ranges=plan.gaps)
    write=lambda:(out/'replay.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
    write()
    (out/'manifest.json').write_text(json.dumps({'jobs':jobs}),'utf8')
    start=time.monotonic()
    with (out/'worker.log').open('wb') as log:
        proc=subprocess.Popen([sys.executable,'-B','-X','utf8',str(src/'firered_aed_worker.py'),'--device','cuda',
               '--manifest',str(out/'manifest.json'),'--output',str(out/'results.json'),'--model-dir',str(a.model.resolve())],stdout=log,stderr=log)
        try:code=proc.wait(timeout=a.limit)
        except subprocess.TimeoutExpired:
            import psutil
            for child in reversed(psutil.Process(proc.pid).children(recursive=True)):
                try:child.kill()
                except psutil.NoSuchProcess:pass
            if proc.poll() is None:proc.kill()
            proc.wait(timeout=10);code=124
    report.update(exit_code=code,worker_wall_s=time.monotonic()-start);write()
    if code:raise SystemExit(code)
    result=json.loads((out/'results.json').read_bytes())
    normalized=sparse_result(result,jobs);tokens=flatten_segment_tokens(normalized)
    assert all(any(a<=(w['start']+w['end'])/2<b for a,b in plan.gaps) for w in tokens)
    payload=dict(segments=list(raw),references=list(raw))
    context=NS(task_language='zh',requested_language='zh',job_id='offline',media_identity={},cancellation_token=None)
    audit_primary(payload,vad,context,duration=seconds,legacy=NS(record_run_event=lambda *a,**k:None),
                  runner=None,source='api',independent=tokens,fill_independent=True)
    import subtitle_core  # Initialize subtitle rules in the same order as the application.
    from twobyteasr.recognition.overlap_fill import add_overlap_rows
    optional=add_overlap_rows(context.speech_coverage,payload,tokens,insert=False)
    report.update(optional_overlap_candidates=len(optional),computed=result['telemetry']['computed_chunks'],inference_s=result['inference_ms']/1000,
                  normalized=normalized['metadata'],token_count=len(tokens),source_examples=tokens[:5],
                  added_rows=len(payload['segments'])-len(raw),real_provider_requests=0,
                  batch_sizes=[b['size'] for b in result['telemetry']['batches']])
    write();print({k:report[k] for k in ('gaps','pieces','windows','worker_wall_s','token_count','added_rows')})
if __name__=='__main__':main()
