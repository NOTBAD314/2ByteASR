"""Bounded alternating trials of the real list mapper with QCoreApplication heartbeat."""
import json
import os
from pathlib import Path
from time import process_time_ns
from types import SimpleNamespace
from time import perf_counter_ns
import sys

from .compare import summary,interval
from .recorder import Recorder


def workload(n):
    from twobyteasr.playback import list_map
    def spec(start):
        # Repeated clips and a cut through the first shot. No media or user data.
        runs=[SimpleNamespace(path='film',start_ms=(i%25)*4000+(start if i==0 else 0),
                              end_ms=(i%25+1)*4000) for i in range(n)]
        return SimpleNamespace(runs=runs,duration_ms=4000*n-start,track_id='V1',sound=None)
    a,b=spec(0),spec(2000)
    def step():
        pos=list_map.find(a,b,0)
        if pos is None or pos.shift!=2000 or pos.until!=b.duration_ms:
            raise ValueError('bad mapping')
    return step


def run(folder):
    if not {'EXCLUSIVE_PERFORMANCE','CPU_BENCHMARK'}.intersection(os.getenv('DEVQ_HELD','').split(',')):
        raise RuntimeError('devq bench required')
    from PySide6.QtCore import QCoreApplication
    app=QCoreApplication([])
    bench={}
    for count in (3,250,1000,5000):
        step=workload(count)
        times=[]
        for i in range(31):
            t=perf_counter_ns()
            step()
            times.append((perf_counter_ns()-t)/1e6)
        bench[count]=dict(first=times[0],warm=summary(times[1:]))
    pairs=[]
    cpu_pairs=[]
    for i in range(24):
        times={}
        cpu={}
        for on in ((0,1) if i%2==0 else (1,0)):
            recorder=Recorder(folder,journal=True,adaptive=True).start(app) if on else None
            t=perf_counter_ns()
            cpu_start=process_time_ns()
            for j in range(100):
                if recorder:
                    with recorder.span('operation',j):
                        step()
                else:
                    step()
                app.processEvents()
            cpu[on]=(process_time_ns()-cpu_start)/1e6
            times[on]=(perf_counter_ns()-t)/1e6
            if recorder:
                recorder.close()
        pairs.append([times[0],times[1]])
        cpu_pairs.append([cpu[0],cpu[1]])
    ci,kind=interval([(b/a-1)*100 for a,b in pairs])
    return dict(mapping=bench,paired_ms=pairs,overhead_percent=ci,interval=kind,
                job=int(os.getenv('DEVQ_JOB_ID',0)),cpu_ms=cpu_pairs,steps=100,
                under_budget_in_sample=ci[-1]<=2,demonstrated=None)


if __name__=='__main__':
    folder=Path(sys.argv[1])
    folder.mkdir(parents=True,exist_ok=True)
    result=run(folder)
    (folder/'overhead.json').write_text(json.dumps(result,indent=2),'utf8')
    print(json.dumps(result))
