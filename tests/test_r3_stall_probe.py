from scripts.studio_stall_probe import correlate, snapshot
import os
import threading

import psutil


def test_correlate_exposes_missing_boundaries_without_inventing_a_cause():
    rows = [dict(name='undo', elapsed=95, start_ns=0),
            dict(name='W', elapsed=120, start_ns=40_000_000, gc_ms=0.7),
            dict(name='split', elapsed=600, start_ns=200_000_000)]
    samples = [dict(ns=n, ui=u, available=2000, read=b)
               for n,u,b in [(0,0,0),(39_000_000,.004,60),(170_000_000,.012,70)]]
    short, clipped = correlate(rows, samples)
    assert short['name'] == 'W' and short['envelope_ms'] == 131
    assert short['delta'] == dict(ui=.008,read=10) and short['gc_ms'] == .7
    assert clipped['name'] == 'split' and 'delta' not in clipped


def test_observer_only_records_counters():
    data = snapshot(psutil.Process(os.getpid()),threading.get_native_id())
    assert data['ui'] is not None and data['rss'] > 0
    assert all(v is None or isinstance(v,(float,int)) for v in data.values())


def test_external_sampler_survives_a_blocked_interpreter(tmp_path):
    import json
    import sys
    import subprocess
    from pathlib import Path
    import pytest
    from scripts.studio_stall_probe import wait_with_samples
    if sys.platform != 'win32':
        pytest.skip('controlled Windows wait')
    script = """
import ctypes as c
import json, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from studio_stall_probe import gui_sampler
rows=[]
active=None
def elapsed():
    return (time.perf_counter_ns()-start)/1e6
gui_sampler(Path.cwd(), lambda: active, elapsed)
deadline=time.monotonic()+5
while not Path('sample-ready').is_file():
    assert time.monotonic()<deadline
    time.sleep(.02)
for kind, dll in [('wait', c.WinDLL), ('held', c.PyDLL)]:
    sleep=dll('kernel32').Sleep
    sleep.argtypes=[c.c_uint32]
    sleep.restype=None
    start=time.perf_counter_ns()
    active=dict(name=kind,start_ns=start)
    sleep(1100)
    active['elapsed']=elapsed()
    rows.append(active)
    active=None
    time.sleep(.25)
Path('rows.json').write_text(json.dumps(rows))
"""
    scripts = Path(__file__).resolve().parents[1]/'scripts'
    with subprocess.Popen([sys.executable,'-B','-I','-c',script,str(scripts)],cwd=tmp_path,
                          creationflags=subprocess.CREATE_NO_WINDOW) as p:
        try:
            assert wait_with_samples(p,tmp_path,12)==0
        finally:
            if p.poll() is None:
                p.kill()
    rows=json.loads((tmp_path/'rows.json').read_bytes())
    samples=json.loads((tmp_path/'system-samples.json').read_bytes())
    first,held=correlate(rows,samples)
    assert all(row['elapsed']>=1000 and 'delta' in row for row in (first,held))
    assert len(first['stack_samples'])>2
    # A background Python sampler cannot traverse the UI stack during this call.
    assert not [r for r in held['stack_samples'] or [] if r[0]-held['start_ns'] < 900_000_000]
