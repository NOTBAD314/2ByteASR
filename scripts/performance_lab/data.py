"""Read the original matched receipts. Never send raw reports to the HTML renderer."""
from collections import defaultdict
import json
import csv
from pathlib import Path
from zipfile import ZipFile
from .recorder import clean, numeric, MODULES

OPS = set("""split Q W delete ripple select undo redo seek zoom drag copy paste caption-select
caption-write caption-undo timeline-scroll timeline-zoom razor-hover caption-split caption-merge play pause list-scroll export-panel save reopen open
startup one-frame desktop mpv_video seek_after pick_for_followup edit_for_followup scroll_after undo_after""".split())
SIZES = {'A':50,'C':500,'D':2500,'E':10000}


def read(file):
    return json.loads(Path(file).read_bytes())


def duration(x):
    if not numeric(x) or x<0:
        raise ValueError('bad latency')
    return round(x,5)


def ledger_rows(rows, transactions):
    tx = [json.loads(s) for s in transactions.read_bytes().splitlines()]
    tx = [e for e in tx if e['op'] in ('studio_native','studio_checkout')]
    n=0
    for row in rows:
        book=row['ledger']
        row['rev']=n
        for wire in book.get('wire',[]):
            if wire['operation'] in ('studio_native','studio_checkout'):
                receipt=tx[n]
                n+=1
                if (receipt['op']!=wire['operation'] or receipt['revision']!=n or
                    any(receipt[k]!=wire[k] for k in ('request_bytes','response_bytes','roundtrip_ms'))):
                    raise ValueError('Rust receipt mismatch')
                row['core_ms']=receipt['core_us']/1000
        total=sum(x[1] for x in book['spans'].values())/1e6
        if not 0<=total-row['elapsed']<max(2,row['elapsed']*.1):
            raise ValueError('inconsistent exclusive timers')
    if n!=len(tx):
        raise ValueError('missing Rust edits')


def compact(row, ordinal):
    op=row['name']
    if (op not in OPS or row.get('mismatch') or row.get('frame_timeout')
            or row.get('failed') or row.get('timeout')):
        raise ValueError('invalid action or incorrect result')
    book=row.get('ledger',{})
    start=row.get('start_ns',book.get('origin_ns'))
    r=dict(op=op,ms=duration(row['elapsed']),i=int(row.get('iteration',0)),seq=ordinal,
           trace=int(row.get('trace',ordinal+1)),start=start)
    for k in ('dispatch','gc_ms','paints','ui_mcycles','first_turn','rev','core_ms'):
        if k in row:
            r[k]=duration(row[k])
    if row.get('stack_samples'):
        r['stacks']=[[(Path(mod).stem,int(line)) for mod,fn,line in frames if Path(mod).stem in MODULES]
                     for tick,gap,frames in row['stack_samples']]
    if book:
        r['pixels']=book.get('paint_pixels',0)
        r['changed']=book.get('rows_changed',0)
        r['cost']={k:round(v[1]/1e6,4) for k,v in book['spans'].items()}
        # Finish-order events. Never turn an aggregate into a fictional interval.
        r['bars']=[[k,round((a-start)/1e6,4),round((b-a)/1e6,4),d,1]
                   for k,a,b,d in book['timeline'] if b-a>=100000 or k in ('ipc','projection','seek')]
    return r


def _check_lab_receipt(report):
    """Validate the matched workflow before filtering or pairing either arm."""
    from collections import Counter
    from .compare import rank

    repeat = report['repeat']
    if type(repeat) is not int or not 1 <= repeat <= 100:
        raise ValueError('invalid repeat count')
    # Both arms can lose the same failed operation. Pairwise equality alone
    # cannot detect this. Extended follow-up operations are separate.
    required = dict(select=5, undo=10, redo=5, split=1, Q=1, W=1, delete=1, ripple=1, seek=3)
    counts = Counter()
    frames = defaultdict(list)
    groups = defaultdict(list)
    for row in report['rows']:
        name = row['name']
        groups[name].append(row)
        if name in required:
            iteration = row.get('iteration')
            if type(iteration) is not int or not 0 <= iteration < repeat:
                raise ValueError('invalid iteration')
            counts[iteration, name] += 1
            if name == 'seek':
                frames[iteration].append(row.get('expected_frame'))
    for i in range(repeat):
        if any(counts[i, name] != n for name, n in required.items()):
            raise ValueError('incomplete matched operation sequence')
        if frames[i] != [25, 150, 50]:
            raise ValueError('unexpected seek frame sequence')

    # The producer omits quantiles for small buckets. Check the statistics
    # actually supplied against the raw observations, never fill in a failure.
    for name, stats in report.get('summary', {}).items():
        rows = groups[name]
        if not rows or stats['n'] != len(rows):
            raise ValueError('operation count mismatch')
        for key in ('elapsed', 'desktop_ms', 'mpv_video_ms'):
            if key not in stats:
                continue
            bucket = stats[key]
            values = [duration(r[key]) for r in rows if key in r]
            if not values or bucket['n'] != len(values):
                raise ValueError('latency sample count mismatch')
            for label, pct in (('p50', 50), ('p95', 95), ('p99', 99), ('maximum', 100)):
                if label in bucket and duration(bucket[label]) != rank(values, pct):
                    raise ValueError('latency summary mismatch')


def load(home, labels=None, group='lab', transactions=None):
    result=[]
    for entry in read(home/'runs.json'):
        label,size,turn=entry['tree'],entry['size'],entry['turn']
        if labels and label not in labels:
            continue
        if size not in SIZES or not label.isalnum() or type(turn)!=int:
            raise ValueError('unsupported scenario')
        path=home/f'{size}-{turn}-{label}'/size
        d=read(path/'metrics.json')
        if (type(entry['code']) is not int or entry['code'] or not entry['completed'] or entry['errors'] or not d['completed']
                or d['errors'] or d.get('exception') or not d['rows'] or d['cues']!=SIZES[size]):
            raise ValueError('incomplete or failed benchmark')
        if d.get('lab') == 'off':
            _check_lab_receipt(d)
        if transactions:
            ledger_rows(d['rows'],transactions)
        rows=[]
        for i,row in enumerate(d['rows']):
            r=compact(row,i)
            rows.append(r)
            if 'expected_frame' in row:
                method=row.get('readback')
                if method not in ('desktop','mpv_video') or row['expected_frame']!=row.get('observed_frame'):
                    raise ValueError('wrong frame')
                rows.append(dict(op=method,ms=duration(row[method+'_ms']),i=r['i'],seq=i,
                                 trace=r['trace'],start=r['start']))
        for name,val in [('open',d['open_dispatch_ms']),('startup',d.get('startup_ready_ms')),
                         ('save',d.get('followup',{}).get('durable_ms')),
                         ('reopen',d.get('followup',{}).get('reopen_ms')),('one-frame',d.get('one_frame_ms'))]:
            if val is not None:
                source=d.get('followup',{}) if name in ('save','reopen') else d
                prefix='encode' if name=='one-frame' else name
                rows.append(dict(op=name,ms=duration(val),i=0,seq=-1,
                                 trace=source.get(prefix+'_trace') or 0,start=source.get(prefix+'_ns')))
        samples=[]
        if (path/'system-samples.json').exists():
            for e in read(path/'system-samples.json'):
                samples.append(dict(start=e['ns'],rss_mb=e['rss']/1048576,free_mb=e['available']/1048576,
                                    faults=e.get('faults')))
        if d.get('lab') in ('native','light','detail') and not (path/'diagnostic.zip').exists():
            raise ValueError('missing trace archive')
        if (path/'diagnostic.zip').exists():
            with ZipFile(path/'diagnostic.zip') as z:
                events=[clean(e) for e in json.loads(z.read('events.json'))]
            # The local archive has its own zero. Match by trace and the original dispatch mark.
            anchor={e['trace']:e['start'] for e in events if e['stage']=='dispatch'}
            offsets={r['start']-anchor[r['trace']] for r in rows if r['trace'] in anchor}
            if len(offsets)!=1:
                raise ValueError('clock drift')
            if offsets:
                offset=offsets.pop()
                by_id=defaultdict(list)
                for e in events:
                    e['start']+=offset
                    e['end']+=offset
                    if e['trace']:
                        by_id[e['trace']].append(e)
                    if e['stage'] in ('resource','gc','stall','autosave','save','stack'):
                        samples.append(e)
                for r in rows:
                    if not r['start']:
                        continue
                    r['bars']=[]
                    r['cost']=exclusive(by_id[r['trace']])
                    r['pixels']=sum(e.get('pixels',0) for e in by_id[r['trace']])
                    r['stacks']=[e['frames'] for e in by_id[r['trace']] if e.get('frames')]
                    for e in by_id[r['trace']]:
                        r['bars'].append([e['stage'],(e['start']-r['start'])/1e6,
                                          (e['end']-e['start'])/1e6,e['parent'],e['lane']])
                        if e['stage'] in ('operation','save','encode') and e['lane']==1:
                            r['rev']=e['rev']
                        if e['stage']=='core':
                            r['core_ms']=(e['end']-e['start'])/1e6
            if d.get('lab')=='native' and not any(e['stage']=='core' for e in events):
                raise ValueError('native worker not instrumented or trace evicted')
        env={k:d[k] for k in ('fixture_sha256','media_sha256','script_sha256','qt','python','dpr',
                                'window','timeline','player','repeat','clips','cues','method')}
        env.update(depth=d.get('depth',0),lab=d.get('lab','legacy'),
                   mpv=next((v for k,v in d['binaries'].items() if k.lower().endswith('mpv.exe')),None))
        load=entry.get('load',{})
        if entry.get('worker') and entry['worker'] not in d['binaries'].values():
            raise ValueError('worker changed')
        if d.get('lab'):
            if not all(d.get(k) for k in ('mpv_ready','rust_final','startup_ready_ms')):
                raise ValueError('missing readiness evidence')
            if len([r for r in rows if r['op']=='seek'])!=3*d['repeat']:
                raise ValueError('incomplete seek route')
            if any('expected_frame' not in row for row in d['rows'] if row['name']=='seek'):
                raise ValueError('missing frame receipt')
            env['machine']=entry.get('machine')
            env['protocol']=entry.get('protocol')
        if 'followup' in d and not d['followup'].get('history_verified'):
            raise ValueError('save was not verified')
        result.append(dict(group=group,size=size,turn=turn,arm=label,rows=rows,env=env,
                           job=entry.get('job'),calibration=entry.get('calibration'),outside_cpu=entry.get('outside_cpu'),quiet=entry.get('quiet'),
                           load=load,drops=d.get('drops'),gaps=[duration(g[0]) for g in d.get('gaps',[])],
                           samples=samples,commit=entry.get('commit'),worker=entry.get('worker')))
    if not result:
        raise ValueError('no receipts')
    for size in {r['size'] for r in result}:
        same=[r for r in result if r['size']==size]
        if same[0]['env']['lab']=='off' and {r['arm'] for r in same}=={'A','B'}:
            expected=[(i,label) for i in range(len(same)//2) for label in ('AB' if i%2==0 else 'BA')]
            if [(r['turn'],r['arm']) for r in same]!=expected:
                raise ValueError('unpaired launches or unexpected order')
    return result


def replay(root):
    base=root/'tmp/rust7/pairs'
    ev=root/'artifacts/rust-studio-2-dev/evidence/production-r2'
    runs=[]
    for name in ('r2-compareA','r2-histA','r2-current-CD','r2-large-840','r2-ledgerE','r2-lanes-ABBA','r3-samplerE'):
        runs.extend(load(base/name,group=name,transactions=base/name/'E-0-studio/E/profile/rust-transactions.jsonl' if name=='r2-ledgerE' else None))
    from .compare import rank
    for latest in ('r3-scaleACDE','r3-localACDE','r3-warm-ABBA'):
        if (base/latest/'runs.json').is_file():
            runs.extend(load(base/latest,group=latest))
    versions={'daily':'629603ffe','now':'e9022960c','next':'3654747a6','unified':'c640629e8',
              'claude':'3b789c647','start':'8bee850a4'}
    for r in runs:
        r['commit']=versions.get(r['arm'])
        if r['group']=='r2-ledgerE':
            r['env']['lab']='historical-ledger'
    with (ev/'latency.csv').open(encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if row['run']=='r2-daily-pilot':
                continue
            op='mpv_video' if row['operation']=='mpv_readback' else row['operation']
            values=[x['ms'] for r in runs if r['group']==row['run'] and r['size']==row['fixture']
                    and r['commit']==row['source'] for x in r['rows'] if x['op']==op]
            if len(values)!=int(row['n']) or any(abs(rank(values,pct)-float(row[f'p{pct}_ms']))>.001
                                                for pct in (50,95,99)):
                raise ValueError(f"archive mismatch {row['run']} {op}")
    ledger=read(ev/'ledger2.json')
    batch=next(r for r in runs if r['group']=='r2-ledgerE')
    for op in ('split','Q','W','undo','redo'):
        actual=rank([row['core_ms'] for row in batch['rows'] if row['op']==op])
        if actual!=ledger[op]['worker_core_ms']['p95']:
            raise ValueError('trace differs from ledger2')
    return runs


def exclusive(events):
    # Partition overlapping wall time once per lane. Prefer the innermost
    # interval. Synthetic dispatch is an envelope, never a separate cost.
    lanes=defaultdict(list)
    for e in events:
        if e['stage']!='dispatch' and e['end']>e['start']:
            lanes[e['lane']].append(e)
    result=defaultdict(float)
    for lane,seq in lanes.items():
        active={}
        markers=[(e[k],on,j) for j,e in enumerate(seq) for k,on in (('start',1),('end',0))]
        prev=0
        for time,on,j in sorted(markers):
            if active and time>prev:
                innermost=max(active.values(),key=lambda e:(e['start'],-e['end']))
                result[str(lane)+'.'+innermost['stage']]+=(time-prev)/1e6
            if on:
                active[j]=seq[j]
            else:
                del active[j]
            prev=time
    return {k:round(v,5) for k,v in result.items()}


def trace_archive(path):
    with ZipFile(path) as archive:
        if archive.getinfo('events.json').file_size>64*1024*1024:
            raise ValueError('oversized trace')
        events=[clean(e) for e in json.loads(archive.read('events.json'))]
    rows=[]
    for e in events:
        if e['stage']=='begin' and not e.get('partial'):
            continue
        if e['stage'] not in ('begin','stall','operation','save','encode','autosave'):
            continue
        until=e['end']
        partial=bool(e.get('partial')) and e['stage']!='stall'
        if partial:
            until=max(s['end'] for s in events if s['trace']==e['trace'])
        subset=[s for s in events if s['end']>=e['start'] and s['start']<=until
                and (s['trace']==e['trace'] or e['stage']=='stall')]
        bars=[[s['stage']+(' …' if s.get('partial') else ''),(s['start']-e['start'])/1e6,
               (max(s['end'],until if partial and s.get('partial') else 0)-s['start'])/1e6,s['parent'],s['lane']]
              for s in subset if s['end']>s['start'] or partial]
        rows.append(dict(op=e['stage'],i=len(rows),start=e['start'],trace=e['trace'],rev=e['rev'],seq=len(rows),
                         ms=(until-e['start'])/1e6,partial=partial,bars=bars,cost=exclusive(subset),
                         stacks=[s['frames'] for s in subset if s.get('frames')]))
    if not rows:
        raise ValueError('no captured intervals')
    return [dict(group='trace',size='trace',turn=0,arm='recording',rows=rows,load={},drops=None,
                 env=dict(cues='—',depth='—',dpr='—',clips='—',lab='trace'),samples=events,
                 gaps=[r['ms'] for r in rows if r['op']=='stall'])]
