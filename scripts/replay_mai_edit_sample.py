"""Read-only MAI boundary and optional ECAPA replay, with isolated output."""
import argparse,json,sys,os
from pathlib import Path
from types import SimpleNamespace as NS

def main():
    args=argparse.ArgumentParser()
    for name in ('cache','truth','output','model'): args.add_argument(name,type=Path)
    args.add_argument('--voice-only',action='store_true')
    a=args.parse_args()
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    from twobyteasr.subtitle_rules.timing import pull_late_starts_to_vad_onsets,finish_display_handoffs
    from twobyteasr.recognition.mai_boundaries import compressed_jobs
    from twobyteasr.recognition.scoped_voiceprint import analyze_audio,segment_windows
    import numpy as np
    def read(n):return json.loads((a.cache/n).read_bytes())
    cues=[NS(**r) for r in read('speaker-evidence/grouped-before-final-timing.json')]
    before=[c.start for c in cues]
    pull_late_starts_to_vad_onsets(cues,read('firered_vad.json')['data']['regions'])
    ends=[c.end for c in cues]
    finish_display_handoffs(cues)
    raw=read('speaker-evidence/aligned.json')
    pcm=np.load(a.cache/'audio_16k.npy',mmap_mode='r')
    jobs=compressed_jobs([NS(**r) for r in read('speaker-evidence/grouped-before-final-timing.json')],len(pcm)/16000,'zh')
    truth=json.loads(a.truth.read_bytes())['cues']
    out=dict(cues=len(cues),truth_rows=len(truth),onset_pulled=sum(c.start<b for c,b in zip(cues,before)),
             bridged=sum(c.end>b for c,b in zip(cues,ends)),max_bridge_ms=round(1000*max(c.end-b for c,b in zip(cues,ends))),
             compressed=[j['id'] for j in jobs],windows=len(segment_windows(raw)))
    if a.voice_only:
        from replay_voice_calibration import measure
        result=measure(raw,pcm,cues,truth,a.model,root)
        previous=json.loads(a.output.read_bytes()) if a.output.exists() else {}
        previous['voice_calibration']=result
        previous['ecapa']=result['automatic']
        previous['example_probe']=next((r for r in result['policy_scores'] if abs(r['start']-257.634)<.01),None)
        previous['last_probe']=max(result['policy_scores'],key=lambda r:r['start'],default=None)
        previous['windows']=len(segment_windows(raw))
        temp=a.output.with_suffix('.new.json')
        temp.write_text(json.dumps(previous,ensure_ascii=False,indent=2),'utf8')
        temp.replace(a.output)
        print(json.dumps(result['distribution'],ensure_ascii=False))
        return
    from twobyteasr.recognition.mai_boundaries import repair_compressed
    ctx=NS(task_language='zh',speaker_recovery={})
    api=NS(add_review_item=lambda *args,**kw:None,record_run_event=lambda *args,**kw:None)
    original=[NS(**r) for r in read('speaker-evidence/grouped-before-final-timing.json')]
    repair_compressed(original,pcm,len(pcm)/16000,api,ctx)
    out['local_alignment']=ctx.speaker_recovery
    a.output.write_text(json.dumps(out,indent=2),'utf8')
    report=analyze_audio(raw,pcm,model_dir=a.model,main_python=sys.executable,worker_path=root/'speaker_embed_worker.py',segment_review=True)
    out['ecapa']=report.get('segment_decisions',[])
    out['last_probe']=(report.get('segment_scores') or [None])[-1]
    out['example_probe']=next((r for r in report.get('segment_scores',[]) if abs(r['start']-257.634)<.01),None)
    a.output.write_text(json.dumps(out,indent=2),'utf8')

if __name__=='__main__': main()
