"""Aggregate the preserved complete-window trace. Nested timings are inclusive."""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import median


def stats(values):
    values = sorted(values)
    def percentile(q):
        return values[math.ceil(len(values)*q)-1]
    return [len(values), median(values), percentile(.95), percentile(.99), values[-1]]


def summarize(path):
    data = json.loads(path.read_bytes())
    if not data['completed'] or data['errors'] or not data.get('mpv_ready'):
        raise ValueError(f'Incomplete or incorrect measurement {path}')
    groups = defaultdict(list)
    for row in data['rows']:
        if row.get('mismatch') or row.get('architecture_errors') or row.get('frame_timeout'):
            raise ValueError(row)
        metrics = {k:row[k] for k in ('elapsed', 'dispatch', 'first_turn', 'ready_ms', 'paint_begin_ms',
            'transaction_ack_ms','timeline_paint_ms','list_paint_ms','razor_paint_ms',
            'desktop_ms', 'mpv_video_ms', 'gc_ms', 'python_rss', 'rust_rss', 'net_allocated_blocks',
            'handles', 'threads', 'wire_bytes', 'request_bytes', 'response_bytes') if k in row}
        metrics['after_dispatch_ms'] = row['elapsed'] - row['dispatch']
        for k,v in row.get('costs', {}).items():
            if k.endswith('_us'):
                label=k.strip('_')[:-3]
                if label in ('timeline_paint','list_paint'):
                    label += '_work'
                metrics[label+'_ms'] = v/1000
        req = row.get('requests', [])
        if data['mode'] == 'unified' and row['name'] in {'Q','W','split','delete','ripple','undo','redo'}:
            expected = 'studio_checkout' if row['name'] in {'undo','redo'} else 'studio_native'
            mutations = [x['op'] for x in req if x['op'] in {'studio_checkout','studio_native','studio_edit'}]
            if mutations != [expected] or row.get('command') != 'NativeCursor':
                raise ValueError((path,row['iteration'],row['name'],mutations,row.get('command')))
        if req:
            metrics['core_ms'] = sum(x.get('core_us',0) for x in req)/1000
            metrics['ipc_overhead_ms'] = sum(x['roundtrip_ms'] for x in req) - metrics['core_ms']
        for key,value in metrics.items():
            if value is not None:
                for period in ('all','first_round' if row['iteration']==0 else 'warm'):
                    groups[row['name'],period,key].append(value)
    for key,values in sorted(groups.items()):
        yield [path.parent.parent.name, data['size'], *key, *stats(values)]


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('output',type=Path)
    cli.add_argument('metrics',nargs='+',type=Path)
    args = cli.parse_args()
    rows = [r for src in args.metrics for r in summarize(src)]
    with args.output.open('w',encoding='utf-8-sig',newline='') as target:
        writer=csv.writer(target)
        writer.writerow(['run','size','operation','period','metric','n','p50','p95','p99','max'])
        writer.writerows(rows)
