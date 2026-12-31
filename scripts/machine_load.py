"""Who uses the machine while a measurement runs. Its own process, so it never competes for the measured interpreter.

python scripts/machine_load.py OUT.jsonl PARENT_PID [SECONDS]

One line every SECONDS: whole-machine load, the card, and the busiest programs with their video memory. A virtual
machine with a shared card reports no video memory per program: the field is then absent, not zero.
"""
import json
from pathlib import Path
import re
import subprocess
import sys
import time

import psutil


def card():
    try:
        done = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,memory.total,utilization.gpu,utilization.decoder,'
                               'utilization.encoder', '--format=csv,noheader,nounits'], capture_output=True, text=True,
                              timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
        return dict(zip(('used_mb', 'total_mb', 'gpu', 'decode', 'encode'), map(int, done.stdout.split(','))))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def video_memory():
    """Dedicated video memory by process, in MB."""
    import win32pdh
    query, found = win32pdh.OpenQuery(), {}
    try:
        handles = []
        for path in win32pdh.ExpandCounterPath(r'\GPU Process Memory(*)\Dedicated Usage'):
            try:
                handles.append((int(re.search(r'pid_(\d+)', path)[1]), win32pdh.AddCounter(query, path)))
            except win32pdh.error:
                pass
        if handles:
            win32pdh.CollectQueryData(query)
        for pid, handle in handles:
            try:
                value = win32pdh.GetFormattedCounterValue(handle, win32pdh.PDH_FMT_LARGE)[1] >> 20
            except win32pdh.error:
                continue
            if value:
                found[pid] = found.get(pid, 0)+value
    finally:
        win32pdh.CloseQuery(query)
    return found


def main():
    out, parent = Path(sys.argv[1]), psutil.Process(int(sys.argv[2]))
    pause = float(sys.argv[3]) if len(sys.argv) > 3 else 5
    known, began = {}, time.perf_counter()
    psutil.cpu_percent()
    with out.open('a', encoding='utf8') as stream:
        while parent.is_running() and parent.status() != psutil.STATUS_ZOMBIE:
            time.sleep(pause)
            alive, ours = {}, set()
            try:
                ours = {parent.pid, *(p.pid for p in parent.children(recursive=True))}
            except psutil.Error:
                pass
            for process in psutil.process_iter(['pid', 'name']):
                kept = known.get(process.pid)
                if kept is None or kept[0] != process:
                    kept = (process, process.info['name'])
                    try:
                        process.cpu_percent()
                    except psutil.Error:
                        continue
                alive[process.pid] = kept
            known = alive
            try:
                memory = video_memory()
            except Exception:
                memory = {}
            rows = []
            for pid, (process, name) in known.items():
                try:
                    cpu = process.cpu_percent()/psutil.cpu_count()
                    row = dict(pid=pid, name=name, cpu=round(cpu, 1), rss_mb=process.memory_info().rss >> 20)
                except psutil.Error:
                    continue
                if pid in memory:
                    row['video_mb'] = memory[pid]
                if pid in ours:
                    row['ours'] = True
                rows.append(row)
            rows.sort(key=lambda r: (-r.get('video_mb', 0), -r['cpu']))
            kept = rows[:12]+[r for r in rows[12:] if r.get('ours')]
            stream.write(json.dumps(dict(at=round(time.perf_counter()-began, 1), clock=time.strftime('%H:%M:%S'),
                                         cpu=psutil.cpu_percent(), free_mb=psutil.virtual_memory().available >> 20,
                                         card=card(), programs=kept))+'\n')
            stream.flush()


if __name__ == '__main__':
    main()
