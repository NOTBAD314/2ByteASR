"""Interleave only within a devq exclusive reservation."""
import json
import os
from pathlib import Path
import sys
import time
import subprocess
import hashlib
import platform

SCRIPTS=Path(__file__).resolve().parents[1]
ROOT=SCRIPTS.parents[2]


def run(home, arms, sizes, rounds, repeat, mode, extended, depth, dpi):
    if 'EXCLUSIVE_PERFORMANCE' not in os.getenv('DEVQ_HELD','').split(','):
        raise RuntimeError('devq run exclusive required')
    sys.path.insert(0,str(SCRIPTS))
    from verify_studio_pairs import run_on_desktop,Load
    home=home.resolve()
    if not home.is_relative_to(ROOT/'tmp/rust7'):
        raise ValueError('use a fresh directory under tmp/rust7')
    home.mkdir(parents=True)
    identities={}
    for label,(tree,worker) in arms.items():
        commit=subprocess.check_output(['git','-C',str(tree),'rev-parse','HEAD'],text=True,timeout=10).strip()
        dirty=subprocess.check_output(['git','-C',str(tree),'status','--porcelain','--','twobyteasr'],timeout=12)
        if dirty:
            raise ValueError('uncommitted product source')
        identities[label]=dict(commit=commit,worker=hashlib.sha256(Path(worker).read_bytes()).hexdigest())
    protocol=hashlib.sha256(b''.join(path.read_bytes() for path in sorted(Path(__file__).parent.glob('*.py')))).hexdigest()
    machine=[platform.machine(),platform.release(),platform.version(),os.cpu_count(),os.environ.get('PROCESSOR_IDENTIFIER','')]
    calibration=None
    if mode=='native':
        from .clocks import check
        calibration=check()
        if not calibration['shared_clock']:
            raise ValueError('process clocks do not share the same origin')
    started=time.monotonic()
    records=[]
    for size in sizes:
        for turn in range(rounds):
            for name in (list(arms) if turn%2==0 else reversed(arms)):
                tree,worker=arms[name]
                out=home/f'{size}-{turn}-{name}'
                env={k:v for k,v in os.environ.items() if not k.startswith(('TWOBYTE','STUDIO_','QT_','PYTHONPATH'))}
                env.update(STUDIO_LAB=mode,STUDIO_HISTORY=str(depth),STUDIO_EXTENDED=str(int(extended)),
                           TWOBYTE_FOLLOW_EDIT=str(int(extended)),TWOBYTEASR_TEST_ROOT=str(home/'tmp'),
                           TUBAI_JOURNAL_MODE='native',PATH=str(ROOT/'tools/ffmpeg')+os.pathsep+env['PATH'])
                if dpi:
                    env['TWOBYTE_BENCH_DPR']=str(dpi)
                cmd=[sys.executable,'-B','-X','utf8',SCRIPTS/'verify_document_matched.py',
                     '--tree',tree,'--output',out,'--size',size,'--repeat',str(repeat),
                     '--mode','unified','--worker',worker,'--mpv',ROOT/'tools/mpv/mpv.exe']
                load=Load()
                load.start()
                try:
                    code=run_on_desktop(cmd,cwd=ROOT,env=env,output=home/f'log-{out.name}',
                                        timeout=min(330,1100-(time.monotonic()-started)))
                finally:
                    carried=load.close()
                path=out/size/'metrics.json'
                data=json.loads(path.read_bytes()) if path.exists() else {}
                if (subprocess.check_output(['git','-C',str(tree),'rev-parse','HEAD'],text=True,timeout=10).strip()!=identities[name]['commit']
                    or subprocess.check_output(['git','-C',str(tree),'status','--porcelain','--','twobyteasr'],timeout=12)):
                    raise RuntimeError('product source changed during test')
                records.append(dict(**identities[name],job=int(os.getenv('DEVQ_JOB_ID',0)),calibration=calibration,machine=machine,protocol=protocol,tree=name,size=size,turn=turn,load=carried,code=code,
                                    completed=data.get('completed'),errors=data.get('errors')))
                (home/'runs.json').write_text(json.dumps(records),'utf8')
                print(out.name,code,len(data.get('rows',[])),(data.get('exception') or '')[-450:],flush=True)
                if code or not data.get('completed') or data.get('errors'):
                    raise RuntimeError(f'Invalid run {out.name}')
