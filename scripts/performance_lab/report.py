"""Offline renderer and CI evidence. Local report and anonymous trace are separate outputs."""
import json
from pathlib import Path
from .compare import compare, summary, exit_code


def write(folder, runs, location=None, cost=None, incidents=None, controls=None):
    folder.mkdir(parents=True,exist_ok=True)
    checks=compare(runs)
    runs=[dict(r,rows=[x.copy() for x in r['rows']],samples=[x.copy() for x in r['samples']]) for r in runs]
    stats=[]
    for run in runs:
        for op in sorted({r['op'] for r in run['rows']}):
            rows=[r for r in run['rows'] if r['op']==op]
            stats.append(dict(group=run['group'],size=run['size'],turn=run['turn'],arm=run['arm'],
                              op=op,**summary([r['ms'] for r in rows])))
    if incidents:
        (folder/'incidents.json').write_text(json.dumps(incidents,indent=2),'utf8')
    evidence=dict(code=exit_code(checks),checks=checks,location=location,cost=cost,stats=stats)
    for run in runs:
        # Relative, per-process time. Never synthesize time from row ordering.
        times=[r['start'] for r in run['rows']+run['samples'] if r.get('start') is not None]
        origin=min(times,default=0)
        for r in run['rows']+run['samples']:
            if r.get('start') is not None:
                r['at']=round((r['start']-origin)/1e6,3)
            if r.get('end') is not None:
                r['ms']=round((r['end']-r['start'])/1e6,3)
            r.pop('start',None)
            r.pop('end',None)
    evidence['sessions']=[{k:v for k,v in run.items() if k not in ('rows','samples')} for run in runs]
    (folder/'ci.json').write_text(json.dumps(evidence,indent=2,allow_nan=False),'utf8')
    payload=json.dumps(dict(runs=runs,checks=checks,location=location,cost=cost,incidents=incidents,controls=controls),
                       separators=(',',':'),allow_nan=False).replace('<',r'\u003c')
    template=Path(__file__).with_name('report.html').read_text('utf8')
    (folder/'index.html').write_text(template.replace('__PAYLOAD__',payload),'utf8')
    return evidence['code']
