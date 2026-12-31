"""Studio Performance Lab. Run with the checkout's .venv-main Python."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from performance_lab.compare import compare, locate
from performance_lab.data import SIZES, load, replay, read, trace_archive
from performance_lab.recorder import export
from performance_lab.report import write
from performance_lab.run import ROOT, run


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='action',required=True)
    stage=sub.add_parser('_stage',help=argparse.SUPPRESS)
    stage.add_argument('task',choices=['build','measure'])
    stage.add_argument('plan',type=Path)
    g=sub.add_parser('git',help='low-priority isolated Git comparison')
    g.add_argument('refs',nargs=2)
    g.add_argument('--out',required=True,type=Path)
    g.add_argument('--devq',type=Path,default=ROOT/'tmp/studio2-intake/devtools/devq/devq.py')
    g.add_argument('--sizes',choices=SIZES,nargs='+',default=['A'])
    g.add_argument('--rounds',type=int,choices=range(1,13),default=2)
    g.add_argument('--repeat',type=int,choices=range(1,31),default=1)
    g.add_argument('--depth',type=int,default=0)
    g.add_argument('--dpr',type=float)
    g.add_argument('--extended',action='store_true')
    g.add_argument('--find',help='identify first measured regression of this operation at the first size')
    g.add_argument('--limit',type=int,choices=range(11),default=2)
    for name in ('replay','report','compare','locate','export','trace','recover'):
        c=sub.add_parser(name)
        c.add_argument('--out',type=Path,required=True)
        if name in ('report','replay'):
            c.add_argument('--cost',type=Path)
        if name=='replay':
            c.add_argument('--controls',type=Path)
            c.add_argument('--root',type=Path,default=ROOT)
            c.add_argument('--append',type=Path,nargs='*',default=[])
        if name=='report':
            c.add_argument('folder',type=Path)
            c.add_argument('--ci',action='store_true')
        if name in ('trace','export','recover'):
            c.add_argument('events',type=Path)
        if name=='locate':
            c.add_argument('good')
            c.add_argument('bad')
            c.add_argument('folders',type=Path,nargs='+')
            c.add_argument('--repo',type=Path,default=Path.cwd())
            c.add_argument('--op',required=True)
            c.add_argument('--size',choices=SIZES,required=True)
        if name=='compare':
            c.add_argument('--child-scheduled',action='store_true',help=argparse.SUPPRESS)
            c.add_argument('--a',type=Path,nargs=2,metavar=('TREE','WORKER'),required=True)
            c.add_argument('--b',type=Path,nargs=2,metavar=('TREE','WORKER'),required=True)
            c.add_argument('--sizes',choices=SIZES,nargs='+',default=['A'])
            c.add_argument('--rounds',type=int,choices=range(1,13),default=2)
            c.add_argument('--repeat',type=int,choices=range(1,31),default=2)
            c.add_argument('--depth',type=int,default=0)
            c.add_argument('--dpr',type=float)
            c.add_argument('--mode',choices=['off','light','detail','native'],default='off')
            c.add_argument('--extended',action='store_true')
            c.add_argument('--devq',type=Path,default=ROOT/'tmp/studio2-intake/devtools/devq/devq.py')
    return p


def main():
    args=parser().parse_args()
    if args.action in ('git','_stage'):
        from performance_lab.versions import stage,experiment
        return stage(args) if args.action=='_stage' else experiment(args)
    out=args.out.resolve()
    if args.action=='recover':
        from performance_lab.flight import recover
        export(recover(args.events),out)
        return 0
    if args.action=='trace':
        write(out,trace_archive(args.events))
        return 0
    if args.action=='export':
        export(read(args.events),out)
        return 0
    cost=read(args.cost) if getattr(args,'cost',None) else None
    if args.action=='replay':
        runs=replay(args.root)
        for i,home in enumerate(args.append):
            runs.extend(load(home,group=f'GUI-{i+1}'))
        from performance_lab.incidents import audit
        controls=None
        if args.controls:
            controls={}
            for side in ['before','after']:
                paths=[args.controls/f'lab-phase2-controlled-{i}-{side}' for i in range(1,4)]
                controls[side]=[read(path/'result.json') for path in paths]
                group=trace_archive(paths[0]/'synthetic.zip')
                group[0].update(group='controlled',arm=side)
                runs.extend(group)
        write(out,runs,cost=cost,incidents=audit(args.root),controls=controls)
        return 0
    if args.action=='report':
        code=write(out,load(args.folder),cost=cost)
        return code if args.ci else 0
    if args.action=='compare':
        if not 0<=args.depth<=200 or len(set(args.sizes))!=len(args.sizes):
            raise ValueError('invalid depth or repeated size')
        if not os.getenv('DEVQ_HELD'):
            result=subprocess.call([sys.executable,'-B','-X','utf8',args.devq,'run','exclusive',
                '--priority','low','--who','studio-lab','--why','interleaved Studio comparison','--max','1150',
                '--',sys.executable,'-B','-X','utf8',Path(__file__).resolve(),*sys.argv[1:],'--child-scheduled'])
            if result:
                return 2
            from performance_lab.versions import seal
            seal(out,args.devq)
            return write(out,load(out))
        arms={k:[p.resolve(strict=True) for p in v] for k,v in [('A',args.a),('B',args.b)]}
        run(out,arms,args.sizes,args.rounds,args.repeat,args.mode,args.extended,args.depth,args.dpr)
        if '--child-scheduled' in sys.argv:
            return 0
        return write(out,load(out))
    evidence={}
    all_runs=[]
    common=None
    for i,home in enumerate(args.folders):
        batch=load(home,group=f'pair-{i+1}')
        ids={r['arm']:r['commit'] for r in batch}
        if set(ids)!={'A','B'} or not ids['A'] or not ids['B']:
            raise ValueError('missing source identities')
        group=[r for r in batch if r['size']==args.size and r['arm']=='A']
        identity=(ids['A'],group[0]['worker'],group[0]['env'])
        if common and common!=identity or ids['B'] in evidence:
            raise ValueError('inconsistent baseline or duplicate candidate')
        common=identity
        verdict=next(v for v in compare(batch) if v['size']==args.size and v['op']==args.op
                     and v['left']=='A' and v['right']=='B')
        evidence[ids['B']]=verdict
        all_runs.extend(batch)
    if subprocess.check_output(['git','-C',str(args.repo),'rev-parse','--verify','--end-of-options',
                                args.good+'^{commit}'],text=True,timeout=15).strip()!=common[0]:
        raise ValueError('reference does not match good')
    location=locate(args.repo,args.good,args.bad,evidence)
    write(out,all_runs,location)
    print(json.dumps(location))
    return 1 if location['exact'] else 2


if __name__=='__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print('Incomparable:',error,file=sys.stderr)
        sys.exit(2)
