"""Loss-aware reconstruction of the two archived 15-pass runs. No guessed process samples."""
import json
from statistics import median


def audit(root):
    base=root/'tmp/rust7/pairs/r2-lanes-ABBA'
    archive=root/'artifacts/rust-studio-2-dev/evidence/production-r2/lanes-window.json'
    meta=json.loads(archive.read_bytes())['metadata']
    entries=json.loads((base/'runs.json').read_bytes())
    if [(r['turn'],r['tree']) for r in entries]!=[(0,'old'),(0,'new'),(1,'new'),(1,'old')]:
        raise ValueError('wrong order')
    incidents=[]
    for j,entry in enumerate(entries):
        arm=entry['tree']
        run=base/f"E-{entry['turn']}-{arm}/E"
        data=json.loads((run/'metrics.json').read_bytes())
        if (not data['completed'] or data['errors'] or entry['code'] or data['rows']!=entry['rows']
                or data['rust_open']['revision']!=0 or data['rust_final']['revision']!=300
                or len(data['rows'])!=420 or data['cues']!=10000 or data['clips']!=5000
                or any(data[k]!=meta[j][k] for k in ('binaries','fixture_sha256','entry_sha256','open_dispatch_ms'))):
            raise ValueError('inconsistent ABBA evidence')
        worker=next(v for k,v in data['binaries'].items() if 'twobyte-document' in k)
        revision=0
        for i,row in enumerate(data['rows']):
            slot=i%28
            if slot>=25:
                if row['name']!='seek' or row['expected_frame']!=row['observed_frame']:
                    raise ValueError('readback mismatch')
                continue
            op=('split','Q','W','delete','ripple')[slot//5]
            action=('select',op,'undo','redo','undo')[slot%5]
            if (row['operation']!=op or row['name']!=action or row['iteration']!=i//28
                    or (slot%5 and (not row['rust_edit'] or row['command']!='NativeCursor'))):
                raise ValueError('unexpected history order')
            revision+=int(slot%5!=0)
            if row['elapsed']<1000:
                continue
            # Same history position, including the two distinct undos in each block.
            peers=[q for n,q in enumerate(data['rows']) if n%28==slot and q['elapsed']<1000]
            sequence=['select@6000' if op in ('delete','ripple') else 'select@2000',op,'undo','redo','undo']
            incidents.append(dict(id=f"{arm}-{i+1}",arm=arm,turn=entry['turn'],seq=i,
                iteration=row['iteration']+1,op=action,history_op=op,shortest_input=sequence[:slot%5+1],
                cues=data['cues'],clips=data['clips'],dpr=data['dpr'],worker=worker,
                fixture=data['fixture_sha256'],entry=data['entry_sha256'],git_commit=None,
                inferred_revision=[revision-1,revision],index=[row['index'],row['index_after']],
                host_cpu_mean=entry['load']['cpu']['mean'],available_mib=entry['load']['free_mb'],
                gpu_mean=entry['load']['card_3d']['mean'],gpu_memory_mib=entry['load']['card_mb']['mean'],
                peer_cycles=round(median(q['dispatch_mcycles'] for q in peers),3),
                peer_dispatch=round(median(q['dispatch'] for q in peers),3),
                dispatch_share=round(100*row['dispatch']/row['elapsed'],2),
                remaining_after_gc_ms=round(row['dispatch']-row['gc_ms'],3),
                **{k:row[k] for k in ('elapsed','dispatch','dispatch_mcycles','ui_mcycles','gc_ms',
                                       'first_turn','paint_begin_ms','paints','ready_ms')},
                process_cpu=None,rss=None,disk_ms=None,faults=None,rust_ms=None,
                stack=None,background=None,player_ms=None,root_cause=None,
                observed='NativeCursor dispatch before first timeline paint',
                source=f"r2-lanes-ABBA/E-{entry['turn']}-{arm}/E/metrics.json#rows[{i}]"))
        if revision!=300:
            raise ValueError('incomplete revision sequence')
    if len(incidents)!=10:
        raise ValueError('the archive changed')
    return incidents
