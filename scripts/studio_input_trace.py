"""Trace per-input wall spans in microseconds. Parent and child events overlap."""
from collections import Counter
import csv
import json
from pathlib import Path
import sys


def write_trace(sources,output):
    lanes=[]
    flat=[]
    for process,path in enumerate(sources,1):
        report=json.loads(path.read_bytes())
        if not report['completed'] or report['errors'] or not report['mpv_ready']:
            raise ValueError(f'Incomplete window: {path}')
        lanes.append(dict(ph='M',name='process_name',pid=process,tid=0,args=dict(name=report['size'])))
        for seq,row in enumerate(report['rows']):
            op=row['name']
            pid=process
            if row.get('mismatch') or row.get('frame_timeout') or row.get('architecture_errors'):
                raise ValueError((path,seq))
            key=f"{report['size']}-{seq:03d}-{op}"
            lanes.append(dict(ph='M',name='thread_name',pid=pid,tid=seq,args=dict(name=key)))
            counts=Counter()
            def add(name,at,elapsed=None,*,category='python',net=None,extra=None):
                counts[name]+=1
                fields=dict(extra or {})
                if net is not None:fields['net_python_blocks']=net
                event=dict(pid=pid,tid=seq,name=name,cat=category,ts=at,args=fields)
                if elapsed is None:event.update(ph='i',s='t')
                else:event.update(ph='X',dur=elapsed)
                lanes.append(event)
                flat.append([key,row.get('rust_revision'),category,name,counts[name],at,elapsed,net,
                             json.dumps(extra,ensure_ascii=False) if extra else ''])
            for mark in ('transaction_ack_ms','dispatch','timeline_paint_ms','list_paint_ms','ready_ms',
                         'first_turn','elapsed','desktop_ms'):
                if mark in row:add(mark,round(row[mark]*1000),category='milestone')
            for code,ts,duration,reclaimed in row.get('gc_spans',[]):
                add('GC',ts,duration,category='gc',extra=dict(generation=code,collected=reclaimed))
            for name,ts,duration,net,rect in row.get('qt_spans',[]):
                add(name,ts,duration,category='qt',net=net,extra=dict(rect=rect))
            for name,ts,rows in row.get('model_signals',[]):
                add(name,ts,category='model',extra=dict(rows=rows))
            areas=iter(row.get('timeline_regions',[]))
            requests=iter(row.get('requests',[]))
            for name,ts,duration,*allocation in row.get('events_us',[]):
                details=None
                if name=='_timeline_paint':details=next(areas,None)
                if name=='document':details=next(requests,None)
                add(name,ts,duration,net=allocation[0] if allocation else None,extra=details)
            add('input through two turns',0,round(row['elapsed']*1000),category='total',
                net=row['net_allocated_blocks'],extra=dict(counts=dict(row.get('costs',{}))))
    output.mkdir(parents=True,exist_ok=True)
    (output/'trace.json').write_text(json.dumps(dict(traceEvents=lanes),ensure_ascii=False),encoding='utf8')
    with (output/'spans.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow('input revision family span occurrence start_us inclusive_us net_python_blocks details'.split())
        writer.writerows(flat)
    print(len(flat),'events')


if __name__=='__main__':
    write_trace([Path(p) for p in sys.argv[2:]],Path(sys.argv[1]))
