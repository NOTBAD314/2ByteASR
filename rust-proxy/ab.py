"""End-to-end headless A/B with identical source timestamps and a fresh cache."""
import av
import json
import math
from pathlib import Path
import psutil
import statistics
import subprocess as sp
import sys
import tempfile
from time import perf_counter as now
from studio_adapter import worker, picture

psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
exe, game = map(Path, sys.argv[1:])
targets = [4.82, 16.3, 1.16, 29.6, 8.4, 13.2, 26.5, 19.73, 6.7, 22.9, 9.1, 24.5]
drag = [9+i*.073 for i in range(16)]
cuts = [9.999999, 10, 19.999999, 20, 4.5, 24.5]
times = [round(t*1e6) for t in targets+drag+cuts]


def original(src, t):
    with av.open(str(src)) as a:
        s = a.streams.video[0]
        s.thread_count = 2
        target = (t+a.start_time)/1_000_000
        a.seek(math.floor(target/s.time_base), stream=s)
        last = None
        for f in a.decode(s):
            pts = math.ceil(f.pts*f.time_base*1_000_000)-a.start_time
            if pts > t:
                break
            last = pts
        assert last is not None
        return last


def summary(durations):
    return [round(statistics.median(durations[:12]), 2), round(sum(durations[12:28]), 2),
            round(statistics.mean(durations[28:]), 2)]


def compare(src, cache):
    ref, latency = [], []
    for t in times:
        start = now()
        ref.append(original(src, t))
        latency.append(1000*(now()-start))
    print(src.name, 'original median / drag16 / cuts mean ms', summary(latency), flush=True)
    plan = worker(exe, op='plan', mode='auto', source=str(src), seek_ms=summary(latency)[0])
    opts = dict(cache=str(cache), binding=plan['binding'])
    start = now()
    job = sp.run([exe], input=json.dumps(dict(op='build', **opts)).encode(),
                 capture_output=True, timeout=150, check=True)
    print('build', round(now()-start, 2), 'first ms', json.loads(job.stderr.splitlines()[0])['elapsed_ms'],
          'bytes', json.loads(job.stdout)['reserved_bytes'], flush=True)
    start = now()
    with sp.Popen([exe, '--serve'], stdin=sp.PIPE, stdout=sp.PIPE) as proc:
        import threading
        timer = threading.Timer(45, proc.kill)
        timer.start()
        try:
            proc.stdin.write(json.dumps(opts).encode()+b'\n')
            latency = []
            for t, pts in zip(times, ref):
                proc.stdin.write(json.dumps(dict(source_us=t)).encode()+b'\n')
                proc.stdin.flush()
                q = json.loads(proc.stdout.readline())
                assert q['source_pts_us'] == pts and picture(q) is not None, q
                latency.append((now()-start)*1000)
                start = now()
        finally:
            timer.cancel()
            proc.stdin.close()
            proc.wait(5)
    print('proxy median / drag16 / cuts mean ms', summary(latency), flush=True)


with tempfile.TemporaryDirectory(dir=game.parent) as folder:
    root = Path(folder)
    compare(game, root)
    uhd = root/'uhd.mp4'
    sp.run(['ffmpeg','-nostdin','-v','error','-filter_threads','1','-threads','2',
            '-f','lavfi','-i','testsrc2=size=3840x2160:rate=30000/1001:duration=30',
            '-c:v','libx264','-preset','ultrafast','-g','150','-bf','2','-threads','2',
            '-sc_threshold','0',uhd], check=True, timeout=120)
    compare(uhd, root)
