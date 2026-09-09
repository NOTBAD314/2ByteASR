"""Read-only decoder/transport audit on a real source; no GUI clock claims."""
import argparse
import json
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from twobyteasr.video_decode_pipe import VideoDecodePipe


def main():
    args = argparse.ArgumentParser()
    args.add_argument('media')
    args.add_argument('--seconds', type=float, default=6)
    args.add_argument('--count', type=int, default=2)
    args.add_argument('--output', default='tmp/follower-process.json')
    options = args.parse_args()
    pipes = [VideoDecodePipe() for _ in range(options.count)]
    rows, phases = [], []
    try:
        for generation, start_ms in enumerate((0, 611234, 3661234)):
            start = time.perf_counter()
            for pipe in pipes: pipe.request(options.media, start_ms, generation, True, 1.)
            first = {}
            while time.perf_counter()-start < 5 and len(first) != len(pipes):
                for i, pipe in enumerate(pipes):
                    frame = pipe.take_frame()
                    if frame and i not in first:
                        first[i] = dict(ms=(time.perf_counter()-start)*1000, pts=frame.pts_ms,
                                        raw_pts=frame.raw_pts, dts=frame.raw_dts, time_base=frame.time_base)
                time.sleep(.002)
            phases.append(dict(seek=start_ms, first=first))
            current = start_ms
            for rate in (1., 2., 3., 4.):
                phase = f'{start_ms}-{rate:g}x'
                started = time.perf_counter()
                while time.perf_counter()-started < options.seconds:
                    target = current+round((time.perf_counter()-started)*1000*rate)
                    for i, pipe in enumerate(pipes):
                        pipe.request(options.media, target, generation, False, rate)
                        frame = pipe.take_frame()
                        if frame:
                            rows.append(dict(phase=phase, pipe=i, at=time.perf_counter(), pts=frame.pts_ms,
                                demand=target, raw_pts=frame.raw_pts, dts=frame.raw_dts))
                    time.sleep(.004)
                current = target
                phases.append(dict(phase=phase, stats=[p.snapshot() for p in pipes]))
        result = dict(phases=phases, frames=rows)
        for phase in phases:
            if 'phase' not in phase: print(phase, flush=True); continue
            for i in range(len(pipes)):
                frames=[r for r in rows if r['phase']==phase['phase'] and r['pipe']==i]
                gaps=sorted((b['at']-a['at'])*1000 for a,b in zip(frames,frames[1:]))
                fps=(len(frames)-1)/(frames[-1]['at']-frames[0]['at']) if len(frames)>1 else 0
                print(phase['phase'], i, round(fps,2), round(gaps[int(len(gaps)*.95)],2) if gaps else None,
                      'lag',max((r['demand']-r['pts'] for r in frames),default=None), flush=True)
        Path(options.output).write_text(json.dumps(result, indent=2), encoding='utf8')
    finally:
        for pipe in pipes: pipe.close()


if __name__ == '__main__': main()
