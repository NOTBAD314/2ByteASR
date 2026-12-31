"""Summarize ablations and export a Chromium trace from the Qt/Rust clock."""
import csv
import json
from collections import defaultdict
import math
from pathlib import Path
import pstats
from statistics import median
import sys


def write(dest, columns, rows):
    with dest.open('w',encoding='utf-8-sig',newline='') as target:
        writer=csv.writer(target)
        writer.writerow(columns)
        writer.writerows(rows)


def summary(data,out):
    report=json.loads((data/'metrics.json').read_bytes())
    assert report['completed'] and not report['errors'] and report['diagnostic_only']
    groups=defaultdict(list)
    trace=[]
    stamp=0
    for index,row in enumerate(report['rows'],1):
        name=row['name']
        profile=data/f'{index}-{name}.prof'
        for key,x in row.get('qt_events',{}).items():
            if not profile.exists():
                groups[row['layer'],name,key].append(x)
        if name!='select':
            assert not row.get('architecture_errors') and not row.get('mismatch')
            assert row['command']=='NativeCursor'
            core=row['core_us']/1000
            ipc=sum(req['roundtrip_ms'] for req in row['requests'] if req['op'] in ('studio_native','studio_checkout'))
            if not profile.exists():
                for key,level,value in [('core',1,core),('roundtrip',2,ipc),('ui',row['layer'],row['elapsed'])]:
                    groups[level,name,key].append(value)
        if not profile.exists():
            for key in ('dispatch','elapsed','first_turn','ready_ms','paint_begin_ms','paints','paint_area',
                        'model_resets','dataChanged','layoutChanged','rowsInserted','rowsRemoved',
                        'gc_ms','net_allocated_blocks','python_rss','rust_rss'):
                if key in row:groups[row['layer'],name,key].append(row[key])
            for key,v in row['costs'].items():
                groups[row['layer'],name,key].append(v)
        stamp+=1000
        for key,at,duration in row['events_us']:
            trace.append(dict(name=key,ts=stamp+at,dur=duration,ph='X',tid=1,pid=row['layer'],
                              args={'input':name,'step':index}))
        stamp+=round(row['elapsed']*1000)
    def stats(values):
        v=sorted(values)
        return (len(v),median(v),v[math.ceil(.95*len(v))-1],v[math.ceil(.99*len(v))-1],max(v))
    write(out/'cost.csv',['layer','input','metric','n','median','p95','p99','max'],
          ((*key,*stats(rows)) for key,rows in sorted(groups.items())))
    (out/'trace.json').write_text(json.dumps(dict(traceEvents=trace,displayTimeUnit='ms')),encoding='utf8')
    lines=[]
    for f in data.glob('*.prof'):
        stats_map=pstats.Stats(str(f)).strip_dirs().stats
        for (src,line,fn),(primitive,n,own,sub,calls) in sorted(stats_map.items(),key=lambda item:-item[1][3])[:100]:
            callers=sorted(calls,key=lambda k:-calls[k][3])
            lines.append([f.stem,src,line,fn,n,round(own*1000,4),round(sub*1000,4),
                          ' | '.join(f'{s}:{l} {c}' for s,l,c in callers[:4])])
    write(out/'calls.csv',['input','file','line','function','calls','self_ms','total_ms','callers'],lines)


if __name__=='__main__':
    path=Path(sys.argv[2])
    path.mkdir(parents=True,exist_ok=True)
    summary(Path(sys.argv[1]),path)
