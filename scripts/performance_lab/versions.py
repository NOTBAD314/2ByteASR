"""Local Git objects only. Keep compilation and desktop reservations separate."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic

from .run import ROOT, SCRIPTS, run
from .data import load
from .compare import compare, locate
from .report import write

REPO=SCRIPTS.parent
PY=[sys.executable,'-B','-X','utf8']


def git(*args, repo=REPO):
    return subprocess.check_output(['git','-C',str(repo),*args],timeout=90,text=True,encoding='utf8').strip()


def commit(ref):
    return git('rev-parse','--verify','--end-of-options',ref+'^{commit}')


def inputs(rev):
    # Include the complete source of both crates, their locks and the embedded field table.
    keys=[git('rev-parse','--verify',rev+':'+p) for p in
          ('rust-document','rust-subtitles','twobyteasr/projects/project_fields.json')]
    return hashlib.sha256('|'.join(keys).encode()).hexdigest()


def prepare(folder,revs):
    if 'BUILD' not in os.getenv('DEVQ_HELD','').split(','):
        raise RuntimeError('devq build required')
    for rev in revs:
        tree=folder/rev
        if not tree.exists():
            git('worktree','add','--quiet','--detach',str(tree),rev)
        if git('rev-parse','HEAD',repo=tree)!=rev or git('status','--porcelain',repo=tree):
            raise ValueError('dirty or mismatched isolated worktree')
        dest=folder/('worker-'+inputs(rev))
        exe=dest/'release/twobyte-document.exe'
        if not exe.exists():
            subprocess.run(['cargo','build','-j','2','--release','--locked','--offline',
                            '--target-dir',str(dest)],cwd=tree/'rust-document',timeout=450,check=True)
        if not exe.is_file():
            raise FileNotFoundError(exe)


def schedule(devq,resource,params,seconds,folder):
    command=[*PY,str(devq),'run',resource,'--priority','low','--who','studio-lab2',
             '--why','Studio Lab Git '+resource,'--max',str(seconds)]
    if resource=='build':
        command+=['--writes',str(folder)]
    subprocess.run([*command,'--',*PY,str(SCRIPTS/'studio_lab.py'),'_stage',*params],check=True)


def seal(folder,devq):
    file=folder/'runs.json'
    rows=json.loads(file.read_bytes())
    job=rows[0]['job']
    if not job or any(r['job']!=job for r in rows):
        raise ValueError('scheduler identity mismatch')
    receipt=json.loads(subprocess.check_output([*PY,str(devq),'show',str(job),'--json'],timeout=20))
    if (receipt['id']!=job or receipt['exit_code']!=0 or
            'EXCLUSIVE_PERFORMANCE' not in receipt['classes']):
        raise ValueError('unconfirmed desktop reservation')
    stats=receipt['stats']
    outside=stats.get('outside_cpu')
    if type(outside) not in (float,int) or not 0<=outside<=100 or type(stats.get('calm_before')) is not bool:
        raise ValueError('incomplete load receipt')
    for r in rows:
        r['outside_cpu']=outside
        r['quiet']=stats['calm_before']
    temp=file.with_suffix('.sealed')
    temp.write_text(json.dumps(rows),'utf8')
    temp.replace(file)


def measure(folder,revs,out,sizes,rounds,repeat,extended,depth,dpr):
    arms={k:(folder/rev,folder/('worker-'+inputs(rev))/'release/twobyte-document.exe')
          for k,rev in zip('AB',revs)}
    run(out,arms,sizes,rounds,repeat,'off',extended,depth,dpr)


def stage(args):
    plan=json.loads(Path(args.plan).read_bytes())
    folder=Path(args.plan).resolve().parent
    revs=plan.pop('revs')
    start=monotonic()
    if args.task=='build':
        prepare(folder,revs)
    else:
        measure(folder,revs,**{**plan,'out':Path(plan['out'])})
    (folder/(args.task+'.seconds')).write_text(str(int(monotonic()-start)+1),'ascii')


def experiment(args):
    out=args.out.resolve()
    if os.getenv('DEVQ_HELD') or not out.is_relative_to(ROOT/'tmp/rust7'):
        raise ValueError('launch outside devq with a new directory under tmp/rust7')
    if not 0<=args.depth<=200 or len(set(args.sizes))!=len(args.sizes):
        raise ValueError('invalid scenario')
    a,b=map(commit,args.refs)
    if a==b:
        raise ValueError('choose two distinct commits')
    out.mkdir(parents=True)
    folder=out/'isolated'
    folder.mkdir()
    plan=folder/'plan.json'
    remaining=1100
    all_runs=[]
    evidence={}
    def pair(target):
        nonlocal remaining
        trial=out/target
        plan.write_text(json.dumps(dict(out=str(trial),revs=[a,target],sizes=args.sizes,
                                        rounds=args.rounds,repeat=args.repeat,extended=args.extended,
                                        depth=args.depth,dpr=args.dpr)),'utf8')
        for phase,resource in [('build','build'),('measure','exclusive')]:
            if remaining<60:
                raise TimeoutError('verification budget exhausted')
            schedule(args.devq,resource,[phase,str(plan)],min(550,remaining),folder)
            remaining-=int((folder/(phase+'.seconds')).read_text('ascii'))
        seal(trial,args.devq)
        group=load(trial,group=target[:10])
        if any(r['commit']!=dict(A=a,B=target)[r['arm']] for r in group):
            raise ValueError('Git identity changed')
        all_runs.extend(group)
        write(trial,group)
        write(out,all_runs)
        if args.find:
            evidence[target]=next(v for v in compare(group) if
                                  v['op']==args.find and v['size']==args.sizes[0])
    try:
        pair(b)
        location=None
        if args.find and evidence[b]['status'] in ('regression','new-tail'):
            location=locate(REPO,a,b,evidence)
            # A monotonic trend is not assumed. Never step over an unknown commit.
            for rev in location['missing'][:args.limit]:
                if remaining<120:
                    break
                pair(rev)
                location=locate(REPO,a,b,evidence)
                if location['exact'] or evidence[rev]['status'] not in ('noise','improved'):
                    break
        return write(out,all_runs,location)
    finally:
        for tree in folder.iterdir():
            if (tree.is_dir() and len(tree.name)==40 and all(c in '0123456789abcdef' for c in tree.name)
                    and tree.resolve()==tree and (tree/'.git').is_file()
                    and git('rev-parse','HEAD',repo=tree)==tree.name and not git('status','--porcelain',repo=tree)):
                git('worktree','remove',str(tree))
