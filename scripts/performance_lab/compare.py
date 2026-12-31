"""Nearest rank summaries. Independent unit for inference is a paired launch."""
from collections import defaultdict
import math
from statistics import median
import subprocess

from .recorder import LEVELS
from .trends import per_pair, shapes


def rank(values,p=95):
    return sorted(values)[max(0,math.ceil(len(values)*p/100)-1)]


def summary(v):
    return dict(n=len(v),p50=rank(v,50),p95=rank(v),p99=rank(v,99),maximum=max(v),
                above=[sum(x>=level for x in v) for level in LEVELS])


def interval(values):
    # Distribution-free two-sided order-statistic interval for paired median.
    n=len(values)
    k=0
    while k<n//2 and 2*sum(math.comb(n,j) for j in range(k+1))/2**n<=.05:
        k+=1
    return [round(x,4) for x in (sorted(values)[max(0,k-1)],median(values),
                                 sorted(values)[-max(1,k)])], ('95%' if k else 'range')


def _valid_load(run):
    """Archived rows may reach compare without going through devq sealing."""
    def number(value):
        return type(value) in (int, float) and 0 <= value < math.inf

    load = run.get('load')
    if not isinstance(load, dict):
        return False
    for group, key in (('cpu', 'mean'), ('free_mb', 'low'), ('card_mb', 'peak')):
        if group == 'card_mb' and group not in load:
            continue
        counters = load.get(group)
        if not isinstance(counters, dict) or not number(counters.get(key)):
            return False
    if load['cpu']['mean'] > 100:
        return False
    outside = run.get('outside_cpu')
    if run['env'].get('lab') == 'off' or outside is not None:
        return number(outside) and outside <= 100 and type(run.get('quiet')) is bool
    return True


def judge(a,b,op):
    def get(run):
        return [r for r in run['rows'] if r['op']==op]
    def values(r):
        return [x['ms'] for x in get(r)]
    if not a or not b or len(a)!=len(b) or any(not get(r) for r in a+b):
        return dict(status='incomparable')
    if not all(_valid_load(r) for r in a+b):
        return dict(status='incomparable', load_warning=True)
    flat=lambda arm:[x for r in arm for x in values(r)]
    va,vb=flat(a),flat(b)
    sa,sb=summary(va),summary(vb)
    def resources(arm):
        samples=[e for run in arm for e in run.get('samples',())]
        return dict(peak_rss_mb=max((e['rss_mb'] for e in samples if 'rss_mb' in e),default=None),
                    peak_vram_mb=max((r['load']['card_mb']['peak'] for r in arm if r['load'].get('card_mb')),default=None),
                    gui_gaps=[sum(x>=t for r in arm for x in r['gaps']) for t in LEVELS],
                    drops=sum(r['drops'] for r in arm) if all(r.get('drops') is not None for r in arm) else None)
    info=dict(a=sa,b=sb,resources=[resources(a),resources(b)],seconds=[sa['above'][-1],sb['above'][-1]],pairs=len(a))
    env_keys=set().union(*(r['env'] for r in a+b))
    info['mismatches']=sorted(k for k in env_keys if any(r['env'].get(k)!=a[0]['env'].get(k) for r in a+b))
    info['load_warning']=any(r.get('quiet') is False or (r.get('outside_cpu') or 0)>=10
                             or r['load'].get('cpu',{}).get('mean',0)>35
                             or r['load'].get('free_mb',{}).get('low',3200)<3200 for r in a+b)
    def result(status):
        return dict(info,status=status)
    if (len(set(r['turn'] for r in a))!=len(a) or
        any(r['env']!=a[0]['env'] for r in a+b) or
        any(x['turn']!=y['turn'] or [r['i'] for r in get(x)]!=[r['i'] for r in get(y)]
            for x,y in zip(a,b))):
        return result('environment')
    for arm in (a,b):
        if any(len({r.get(field) for r in arm})>1 for field in ('commit','worker')):
            return result('environment')
    if a[0]['env'].get('lab') in ('native','detail','light') or a[0]['env'].get('lab')=='off' and not a[0]['env'].get('machine'):
        return result('diagnostic')
    deltas={}
    for p in (50,95):
        diffs=[rank(values(y),p)-rank(values(x),p) for x,y in zip(a,b)]
        deltas[p],info['interval']=interval(diffs)
    info['delta']=deltas
    loads=[r['load'] for r in a+b]
    pressure=lambda x: x['free_mb']['low']<3200
    cpu=[l['cpu']['mean'] for l in loads]
    if a[0]['env'].get('lab')=='off':
        if any(r.get('quiet') is not True or r['outside_cpu']>=10 for r in a+b):
            return result('load')
    if max(cpu)>35 or max(cpu)-min(cpu)>12 or any(pressure(l) for l in loads):
        return result('load')
    if op not in ('open','startup','save','reopen','one-frame'):
        tail=[sum(max(values(r))>=1000 for r in arm) for arm in (a,b)]
        if tail[1] and not tail[0]:
            return result('new-tail' if tail[1]>=2 and len(a)>=3 else 'review-tail')
        if tail[0] and tail[1]:
            return result('existing-tail')
        if tail[0]:
            info['baseline_tail']=True
    # Match the producer's minimum sample count for a frame P95.
    # Never pool desktop and decoder observations to clear that floor.
    if op in ('desktop', 'mpv_video') and min(len(va), len(vb)) < 20:
        return result('insufficient')
    if info['interval']!='95%':
        return result('insufficient')
    for p in (50,95):
        budget=max(2,.1*sa['p'+str(p)])
        if deltas[p][0]>budget:
            return result('regression')
    if all(deltas[p][2]<-max(2,.1*sa['p'+str(p)]) for p in (50,95)):
        return result('improved')
    if any(deltas[p][2]>max(2,.1*sa['p'+str(p)]) for p in (50,95)):
        return result('uncertain')
    return result('noise')


def compare(runs):
    groups=defaultdict(lambda: defaultdict(list))
    for r in runs:
        groups[r['group'],r['size']][r['arm']].append(r)
    verdicts=[]
    for (group,size),arms in groups.items():
        first=next(iter(arms))
        for key in list(arms)[1:]:
            a,b=[sorted(arms[k],key=lambda r:r['turn']) for k in (first,key)]
            for op in sorted({x['op'] for r in a+b for x in r['rows']}):
                check=dict(group=group,size=size,left=first,right=key,op=op,**judge(a,b,op))
                check['signals']=per_pair(check,a,b,lambda r:[x['ms'] for x in r['rows'] if x['op']==op],interval)
                if {'first-action','process-start','accumulating'}.intersection(check['signals']):
                    check['status']='regression'
                if 'single-launch' in check['signals'] and check['status']=='noise':
                    check['status']='uncertain'
                verdicts.append(check)
    shapes(verdicts,runs,interval)
    return verdicts


def exit_code(verdicts):
    states={v['status'] for v in verdicts}
    if states & {'regression','new-tail'}:
        return 1
    if not states or states-{'noise','improved'}:
        return 2
    return 0


def locate(repo,good,bad,evidence):
    """Use measured CI receipts in first-parent order. Never check out the user's tree."""
    def git(*args):
        return subprocess.check_output(['git','-C',str(repo),*args],text=True,timeout=15).strip()
    a,b=[git('rev-parse','--verify','--end-of-options',f'{s}^{{commit}}') for s in (good,bad)]
    chain=git('rev-list','--first-parent','--reverse',a+'..'+b).splitlines()
    if not chain or git('rev-parse',chain[0]+'^1')!=a:
        raise ValueError('not a first-parent range')
    last=a
    missing=[]
    for commit in chain:
        result=evidence.get(commit)
        if result and result['status'] in ('regression','new-tail'):
            return dict(last_good=last,first_bad=commit,exact=not missing,missing=missing,evidence=result)
        if not result or result['status'] not in ('noise','improved'):
            missing.append(commit)
        elif not missing:
            last=commit
    return dict(last_good=last,first_bad=None,exact=False,missing=missing)
