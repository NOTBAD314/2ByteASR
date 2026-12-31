"""Offline comparable operation table. Never pool QWidget and mpv timings."""
import argparse
import csv
import json
import math
from pathlib import Path
from statistics import median


def stats(samples):
    s=sorted(samples)
    if not s:
        return [0,None,None,None,None]
    return [len(s),median(s),s[math.ceil(.95*len(s))-1],s[math.ceil(.99*len(s))-1],s[-1]]


def main(root):
    ev=root/'evidence'
    matrix=[]
    summary={}
    sha=set()
    for label,folder in [
        ('daily-c8e2ed040',ev/'versions/daily'),
        ('claude-5281979f4',ev/'versions/claude'),
        ('studio-5',ev/'versions/isolated'),
        ('studio-6',ev/'versions/six'),
        ('studio-7',ev/'gui/verify-real'),
        ('studio-7-repeat',ev/'gui/repeat')]:
        for path in sorted(folder.glob('*/metrics.json')):
            d=json.loads(path.read_bytes())
            if not d.get('completed') or d.get('errors') or d.get('exception'):
                continue
            case=path.parent.name
            r=d['rows']
            sha.add(d['media_sha256'])
            if any(x.get('architecture_errors') or x.get('mismatch') for x in r):
                raise ValueError(path)
            for name in sorted({x['name'] for x in r}):
                items=[x for x in r if x['name']==name]
                for metric in ['elapsed','dispatch','desktop_ms','mpv_video_ms','gc_ms','core_us',
                               'net_allocated_blocks','python_rss','rust_rss','history_bytes',
                               'request_bytes','response_bytes','shifted','boundary_rows','wire_bytes']:
                    values=[x[metric] for x in items if metric in x]
                    if values:matrix.append([label,case,name,metric,*stats(values)])
            summary[label+'-'+case]=dict(window=d.get('window'),dpr=d.get('dpr'),
               frames=sum('expected_frame' in x and x['expected_frame']==x.get('observed_frame') for x in r),
               commands=sorted({x['command'] for x in r if x.get('command')}),
               followup={k:v for k,v in d.get('followup',{}).items() if k!='source_check'},
               gaps={str(v):sum(x[0]>v for x in d.get('gaps',[])) for v in [50,100,500,1000]},
               max_gap=max((x[0] for x in d.get('gaps',[])),default=None))
    with (root/'latency.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        out=csv.writer(stream)
        out.writerow(['version','size','operation','metric','n','P50','P95','P99','max'])
        out.writerows(matrix)
    summary['media_sha256']=sorted(sha)
    (root/'measurements.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
    print(len(matrix),'rows',list(summary),len(sha),'different media')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    main(parser.parse_args().root.resolve())
