"""Private Studio bench. Separate process and in-GIL samples use the same QPC clock."""
from collections import deque
import json
import os
from pathlib import Path
import sys
import threading
import time

import psutil


def gui_sampler(folder, active, elapsed):
    identity = threading.get_ident()
    pid_file = folder/'sample-owner.json'
    pid_file.write_text(json.dumps([os.getpid(), threading.get_native_id()]), 'ascii')
    def sample():
        last = time.perf_counter_ns()
        while True:
            time.sleep(.035)
            now = time.perf_counter_ns()
            gap, last = round((now-last)/1e6, 2), now
            row = active()
            if row is None or elapsed() < 80:
                continue
            stack = sys._current_frames().get(identity)
            names = []
            while stack and len(names) < 18:
                code = stack.f_code
                names.append((Path(code.co_filename).name, code.co_name, stack.f_lineno))
                stack = stack.f_back
            samples = row.setdefault('stack_samples', [])
            if len(samples) < 80:
                samples.append((now, gap, names))
    threading.Thread(target=sample, daemon=True, name='bench-gui-observer').start()


def snapshot(proc, tid):
    with proc.oneshot():
        cpu = proc.cpu_times()
        io = proc.io_counters()
        mem = proc.memory_info()
        main = next((t for t in proc.threads() if t.id == tid), None)
        return dict(ns=time.perf_counter_ns(), cpu=cpu.user+cpu.system,
                    ui=main.user_time+main.system_time if main else None,
                    rss=mem.rss, faults=getattr(mem,'num_page_faults',None),
                    read=io.read_bytes, write=io.write_bytes,
                    switches=sum(proc.num_ctx_switches()),
                    available=psutil.virtual_memory().available)


def wait_with_samples(child, folder, timeout):
    """Observe only the process started by this harness, including a venv redirector."""
    end = time.monotonic()+timeout
    owner = folder/'sample-owner.json'
    proc = None
    samples = deque(maxlen=7500)
    while child.poll() is None:
        if time.monotonic() >= end:
            return child.wait(timeout=0)
        try:
            if proc is None and owner.exists():
                pid, tid = json.loads(owner.read_bytes())
                candidate = psutil.Process(pid)
                if pid != child.pid and child.pid not in {p.pid for p in candidate.parents()}:
                    raise ValueError('sampler pid outside benchmark')
                proc = candidate
            if proc is not None and proc.is_running():
                samples.append(snapshot(proc,tid))
                if len(samples)==1:
                    (folder/'sample-ready').touch(exist_ok=False)
        except (psutil.NoSuchProcess, psutil.AccessDenied, json.JSONDecodeError):
            pass
        time.sleep(.04)
    (folder/'system-samples.json').write_text(json.dumps(list(samples)), 'utf8')
    return child.returncode


def correlate(rows, samples):
    """Windows page faults include soft faults. An interval is evidence, never a diagnosis."""
    out = []
    for row in rows:
        if row['elapsed'] < 100 or 'start_ns' not in row:
            continue
        start = row['start_ns']
        end = start + round(row['elapsed']*1e6)
        before = next((s for s in reversed(samples) if s['ns'] <= start), None)
        after = next((s for s in samples if s['ns'] >= end), None)
        item = {k:row.get(k) for k in ('name','iteration','operation','elapsed','dispatch','gc_ms',
                                       'ui_mcycles','start_ns','stack_samples')}
        if before and after:
            item['envelope_ms'] = (after['ns']-before['ns'])/1e6
            item['delta'] = {k:after[k]-before[k] for k in ('cpu','ui','faults','read','write','switches','rss')
                             if before.get(k) is not None and after.get(k) is not None}
            item['available'] = after['available']
        out.append(item)
    return out


if __name__ == '__main__':
    folder = Path(sys.argv[1])
    report = json.loads((folder/'metrics.json').read_bytes())
    if not report['completed'] or report['errors']:
        raise ValueError('not a complete run')
    samples = json.loads((folder/'system-samples.json').read_bytes())
    intervals = correlate(report['rows'], samples)
    print(json.dumps(dict(samples=len(samples),thresholds={str(n):sum(r['elapsed']>=n for r in intervals)
                     for n in (100,250,500,1000)}, intervals=intervals)))
