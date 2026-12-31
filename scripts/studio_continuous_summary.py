"""Read the append-only test evidence. Include player failures even when Qt recovered."""
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import median
import sys


def stats(points):
    if not points:
        return [0,None,None,None,None]
    points=sorted(points)
    n=len(points)
    return [n,median(points),points[math.ceil(.95*n)-1],points[math.ceil(.99*n)-1],points[-1]]


def write(path,columns,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)


def summarize(path,folder):
    folder.mkdir(parents=True,exist_ok=True)
    rows=[json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]
    start=next(r for r in rows if r['event']=='ready')
    end=next((r for r in rows if r['event']=='finish'),None)
    minutes=[r for r in rows if r['event']=='minute']
    planned=(end or {}).get('planned',45)
    third=max(1,math.ceil(planned/3))
    faults=[r for r in rows if r['event'] in ('failure','exception','player-error','refused','transport_timeout','seek_lost')
            or r['event']=='saved' and not r['ok']]
    by_phase=defaultdict(list)
    phases=[]
    outputs=[]
    previous=0
    pids=[]
    for i,m in enumerate(minutes):
        number=i+1
        assert number==m['minute'] and m['project_id']==start['id']
        phase=('first','middle','last')[min(2,i//third)]
        mpv=sorted(pid for pid,rec in m['children'].items() if rec[0]=='mpv.exe')
        if mpv and (not pids or pids[-1][1]!=mpv):
            pids.append((number,mpv))
        sound=[r for r in rows if r['event']=='audio' and r['minute']==i]
        pcm=[r for r in rows if r['event']=='audible_span' and r['minute']==i]
        frame_drops=max([0]+[int(r['dropped'] or 0) for r in pcm]+[int(m['player']['frame-drop-count'] or 0)])
        stutters=[b for a,b in zip(pcm,pcm[1:]) if b['position']<=a['position']]
        mix=any({'A1','A2'}<={x[0] for x in a['timeline_audio']} and a['requested'] and not a['silent']
                and a['sink'].get('sink_consumed_bytes',0)>0 for a in sound)
        gpu=[int(v.split(',')[0]) for _,v in m['gpu'] if v and v.split(',')[0].strip().isdigit()]
        stall=max([0]+m['stalls_ms'])
        qc=m['background']['qc']
        faults_in_minute=sum(previous<=r['elapsed']<m['elapsed'] for r in faults)
        previous=m['elapsed']
        outputs.append([number,phase,m['elapsed']-start['elapsed'],m['revisions'],m['depth'],m['reader_pid'],
            '|'.join(mpv),m['rss'],m['rust_rss'],m['tree_rss'],max(gpu,default=None),m['threads'],m['handles'],
            len(m['gc']),sum(x[1] for x in m['gc']),stall,len(m['stalls_ms']),m['background']['saved'],
            m['background']['queue'],qc['submitted'],qc['completed'],qc['discarded'],m['player']['hwdec-current'],
            frame_drops,len(stutters),len(pcm),mix,faults_in_minute,
            bool(mix and len(pcm)>=2 and any(b['consumed'] and b['consumed']>a['consumed']
                 and b['position']>a['position'] for a,b in zip(pcm,pcm[1:]) if a.get('consumed') is not None))])
        for op,dispatch,elapsed in m['latency']:
            for part in ('all',phase):
                if dispatch is not None:by_phase[part,op,'dispatch_ms'].append(dispatch)
                by_phase[part,op,'transport_ack_ms' if op in ('play','pause') else 'two_turn_ms'].append(elapsed)
    for key,measurements in sorted(by_phase.items()):
        phases.append([*key,*stats(measurements)])
    write(folder/'minutes.csv',
          'minute phase elapsed revisions depth rust_pid mpv_pid python_rss rust_rss tree_rss gpu_total_mib_peak threads handles gc_count gc_ms max_gap_ms gaps_over_35_ms saved queue_busy qc_submitted qc_completed qc_discarded hardware_decoder observed_drop_counter_max no_forward_samples pcm_samples two_track_sink_active fault_events continued_after_edit'.split(),outputs)
    write(folder/'latency.csv','phase op metric n p50 p95 p99 max'.split(),phases)
    instances={r['instance'] for r in rows if r.get('instance')}
    last_seen={}
    for r in rows:
        if r.get('instance') and r.get('actor'):
            last_seen[r['instance']]=r['actor']
    outcomes=Counter()
    for actor in last_seen.values():
        outcomes.update(actor.get('transport',{}).get('counts',{}))
    phase_rows=[]
    for phase in ('first','middle','last'):
        group=[r for r in outputs if r[1]==phase]
        if not group:
            continue
        for col,measure in [(7,'python_rss'),(8,'rust_rss'),(9,'tree_rss'),(10,'gpu_mib'),
                            (11,'threads'),(12,'handles'),(14,'gc_time_ms'),(15,'max_gap_ms')]:
            phase_rows.append([phase,measure,*stats([row[col] for row in group if row[col] is not None])])
    write(folder/'resources.csv','phase metric n p50 p95 p99 max'.split(),phase_rows)
    stable=bool(len(instances)<=1 and len(pids)==1 and len({m['reader_pid'] for m in minutes})==1
                and all(m['project_id']==start['id'] and m['revisions']==21*i and m['depth']==i
                        for i,m in enumerate(minutes,1)))
    transport=[m.get('actor',{}).get('transport',{}) for m in minutes]
    last_counts=transport[-1].get('counts',{}) if transport else {}
    drift=[abs(r['presentation']-r['observed']) for r in rows if r['event']=='audible_span'
           and 'presentation' in r and r.get('actor',{}).get('transport',{}).get('state')=='Playing']
    ipc=dict(last_counts=last_counts,observed_across_instances=outcomes,
             pending=transport[-1].get('pending') if transport else None,
             **{k:max([0]+[m.get('actor',{}).get(k,0) for m in rows]) for k in
                ('heartbeat_timeouts','queue_peak','queue_rejections','reconnect_attempts')})
    transport_ok=(not last_counts or (not ipc['pending'] and not ipc['queue_rejections']
        and not any(last_counts.get(k) for k in ('rejected','timeout','failed'))
        and last_counts['submitted']==sum(last_counts.get(k,0) for k in ('completed','superseded','cancelled'))))
    transitions=[x for x in rows if x['event']=='input' and x.get('revision_before')!=x.get('revision')]
    revisions=[x['revision'] for x in transitions]
    report=dict(project=start['id'],minutes=len(minutes),finish=end,counts=Counter(r['event'] for r in rows),
                revisions_in_order=(revisions==list(range(1,1+len(revisions)))) if transitions else None,
                observed_edit_count=len(transitions),
                transport=ipc,clock_lead_ms=dict(zip(('n','median','p95','p99','max'),stats(drift))),
                stable_identity_and_edits=stable,instances=sorted(instances),
                rust_pids=sorted({m['reader_pid'] for m in minutes}),mpv_changes=pids,faults=faults,
                max_gap_ms=max([0]+[m[15] for m in outputs]),
                largest_drop_counter=max([0]+[m[23] for m in outputs]),
                two_track_ack_minutes=sum(bool(m[26]) for m in outputs),
                active_minutes=sum(bool(m[28]) for m in outputs),
                planned=planned,
                completed=bool(end and len(minutes)==planned and end['duration']>=planned*60),
                passed=bool(end and len(minutes)==planned and end['duration']>=planned*60 and not faults and
                            stable and transport_ok and not end['errors'] and all(m[28] and m[15]<1000 for m in outputs)
                            and max(drift,default=0)<1000))
    (folder/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print({k:report[k] for k in ('minutes','mpv_changes','max_gap_ms','largest_drop_counter','active_minutes','completed')})


if __name__=='__main__':
    summarize(Path(sys.argv[1]),Path(sys.argv[2]))
