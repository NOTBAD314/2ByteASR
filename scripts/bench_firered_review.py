"""Bounded read-only GPU sample. Run separately per variant; no checkpoint reuse."""
import argparse,json,os,sys,time,subprocess,runpy
from pathlib import Path

def main():
    p=argparse.ArgumentParser()
    for k in ('source','model','audio','out'):p.add_argument(k,type=Path)
    p.add_argument('--beam',type=int,default=3);p.add_argument('--batch',type=int,default=12)
    p.add_argument('--limit',type=int,default=110);p.add_argument('--child',action='store_true')
    p.add_argument('--warm-repeat',action='store_true');p.add_argument('--windows',type=Path);p.add_argument('--count',type=int,default=12)
    a=p.parse_args();out=a.out.resolve()
    if out.is_relative_to(a.audio.resolve().parent) or out.is_relative_to(a.model.resolve()):p.error('output must be isolated from audio and model inputs')
    out.mkdir(exist_ok=True,parents=True)
    if not a.child:
        log=(out/'worker.log').open('wb')
        start=time.monotonic()
        proc=subprocess.Popen([sys.executable,'-B','-X','utf8',__file__,*sys.argv[1:],'--child'],stdout=log,stderr=subprocess.STDOUT)
        try:code=proc.wait(timeout=a.limit)
        except subprocess.TimeoutExpired:
            import psutil
            parent=psutil.Process(proc.pid)
            for child in reversed(parent.children(recursive=True)):
                try:child.kill()
                except psutil.NoSuchProcess:pass
            if proc.poll() is None:proc.kill()
            proc.wait(timeout=10);code=124
        log.close()
        data=dict(code=code,wall_s=round(time.monotonic()-start,3),timeout_s=a.limit,beam=a.beam,batch=a.batch)
        (out/'run.json').write_text(json.dumps(data),'utf8');print(data);return code
    src=a.source.resolve()
    sys.path[:0]=[str(src),str(src/'third_party/FireRedASR2S')]
    import torch
    from fireredasr2s.fireredasr2.models.module.transformer_decoder import TransformerDecoder
    from twobyteasr.recognition import firered_checkpoints
    # Test 12 means exactly 12, regardless of the current memory-based default.
    firered_checkpoints.batch_budget=lambda *args,**kw:min(a.batch,kw.get('requested') or a.batch)
    original=TransformerDecoder.batch_beam_search
    calls=[]
    def wrapped(self,*args,**kw):
        count=0;torch.cuda.synchronize();start=time.monotonic()
        def sample():
            (out/'last-progress.json').write_text(json.dumps(dict(decoder_steps=count,seconds=time.monotonic()-start,
                peak_bytes=torch.cuda.max_memory_allocated(),batch=args[0].shape[0])),'utf8')
        def tick(*unused):
            nonlocal count
            count+=1
            if count%16==0:sample()
        hook=self.tgt_word_prj.register_forward_hook(tick)
        try:return original(self,*args,**kw)
        finally:
            torch.cuda.synchronize();hook.remove();sample()
            calls.append(json.loads((out/'last-progress.json').read_bytes()))
            (out/'decode.json').write_text(json.dumps(calls),'utf8')
    TransformerDecoder.batch_beam_search=wrapped
    windows=json.loads(a.windows.read_bytes())[:a.count] if a.windows else [(36*i,36*i+38) for i in range(a.count)]
    jobs=[dict(path=str(a.audio.resolve()),segment_id=i+1,offset=start,duration=end-start,sample_offset=round(start*16000),
               samples=round(end*16000)-round(start*16000),sample_rate=16000) for i,(start,end) in enumerate(windows)]
    (out/'manifest.json').write_text(json.dumps(dict(jobs=jobs)),'utf8')
    sys.argv=[str(src/'firered_aed_worker.py'),'--device','cuda','--beam-size',str(a.beam),'--batch-size',str(a.batch),
              '--manifest',str(out/'manifest.json'),'--output',str(out/'results.json'),'--model-dir',str(a.model.resolve())]
    if a.warm_repeat:
        from twobyteasr.recognition.resident_protocol import Weights
        worker=runpy.run_path(sys.argv[0])['main'];cache=Weights()
        worker(cache);(out/'results.json').replace(out/'cold.json')
        worker(cache)
    else:runpy.run_path(sys.argv[0],run_name='__main__')
    return 0
if __name__=='__main__':sys.exit(main())
