"""What recording a playback diagnostic event costs the calling thread, and what
reaches the disk.

    python -X utf8 scripts/benchmark_diagnostic_record.py --out <empty folder> [--events 100000]

Three passes over the same four playback events (overlay lifecycle, media clock
position and owner, position mutation), sent the way the Studio sends them
(``RuntimeTraceWriter.emit`` -> the unified event log):

* counted: 2,000 events with a profiler on the caller, counting pattern matching
  and JSON encoding done by that thread (the goal is 0 and 0);
* timed: ``--events`` events in a tight loop, time per event on the caller;
* written: 20,000 events, waiting for the writer every 500 so none is dropped:
  the time of each call (median, 99th percentile, longest) and the bytes each
  event left in the session folder.

Nothing is written outside ``--out`` (LOCALAPPDATA is pointed there for the run).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

PROJECT = 'D:/Videos/Stream 2026-12-06/session.2byteasr'
EVENTS = (
    ('COMPOSITOR_OVERLAY_LIFECYCLE', dict(caller='video_compositor', project_ms=81234, action='REMOVE',
        operation='REMOVE', overlay_id=0, time_monotonic=5123.25, paused=False, playing=True,
        project_id=PROJECT, revision=42)),
    ('MEDIA_CLOCK_POSITION', dict(owner='mpv', position_ms=81234.567, media_generation=3, seek_generation=9,
        source='PLAYBACK', project_id=PROJECT, revision=42)),
    ('MEDIA_CLOCK_OWNER', dict(owner='mpv', has_video=True, source_path='D:/Videos/Stream 2026-12-06/source.mp4',
        project_id=PROJECT, revision=42)),
    ('POSITION_MUTATION', dict(old_ms=81200.0, new_ms=81234.567, delta_ms=34.567, source='PLAYBACK',
        paused=False, seeking=False, generation=3, project_id=PROJECT, revision=42)),
)


class CallerWork:
    def __enter__(self):
        self.patterns = self.json = 0
        sys.setprofile(self._profile)
        return self

    def __exit__(self, *_exc):
        sys.setprofile(None)

    def _profile(self, frame, event, arg):
        if event == 'c_call':
            owner = getattr(arg, '__self__', None)
            module = getattr(arg, '__module__', None) or ''
            if isinstance(owner, re.Pattern) or module in {'_sre', 're'}:
                self.patterns += 1
            elif module == '_json':
                self.json += 1
        elif event == 'call':
            name = frame.f_code.co_filename.replace(os.sep, '/')
            if '/json/' in name:
                self.json += 1
            elif name.endswith(('/re.py', '/re/__init__.py')):
                self.patterns += 1


def settle(store, trace):
    flush = getattr(store, 'flush_pending', None)
    if callable(flush):
        flush(10)
    else:
        store.snapshot(10)
    trace.flush(10)


def folder_bytes(path):
    return sum(p.stat().st_size for p in Path(path).rglob('*') if p.is_file())


def session(out, name):
    from twobyteasr.diagnostics import editor_diagnostics
    from twobyteasr.diagnostics.event_log import EventStore
    from twobyteasr.diagnostics.runtime_trace import RuntimeTraceWriter
    store = EventStore(out/name)
    editor_diagnostics._INSTANCE = store
    return store, RuntimeTraceWriter()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True)
    parser.add_argument('--events', type=int, default=100000)
    options = parser.parse_args()
    out = Path(options.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error('--out must be an empty folder')
    os.environ['LOCALAPPDATA'] = str(out/'local')
    result = {}

    store, trace = session(out, 'counted')
    for kind, fields in EVENTS:
        trace.emit(kind, dict(fields))
    settle(store, trace)
    with CallerWork() as work:
        for index in range(2000):
            kind, fields = EVENTS[index % 4]
            trace.emit(kind, fields)
    settle(store, trace)
    store.close_store(clean=True)
    result['caller_pattern_calls_per_event'] = round(work.patterns/2000, 2)
    result['caller_json_calls_per_event'] = round(work.json/2000, 2)

    store, trace = session(out, 'timed')
    for kind, fields in EVENTS:
        trace.emit(kind, dict(fields))
    settle(store, trace)
    count = options.events
    samples = []
    clock = time.perf_counter_ns
    started = clock()
    for block in range(0, count, 1000):
        before = clock()
        for index in range(block, min(count, block+1000)):
            kind, fields = EVENTS[index % 4]
            trace.emit(kind, fields)
        samples.append((clock()-before)/min(1000, count-block))
    elapsed = clock()-started
    settle(store, trace)
    losses = dict(store.losses)
    store.close_store(clean=True)
    ordered = sorted(samples)
    result.update(events=count,
                  caller_us_per_event=round(elapsed/count/1000, 3),
                  caller_us_per_event_median_block=round(statistics.median(samples)/1000, 3),
                  caller_us_per_event_worst_block=round(ordered[-1]/1000, 3),
                  tight_loop_not_written={k: v for k, v in losses.items() if 'drop' in k})

    store, trace = session(out, 'written')
    settle(store, trace)
    written = 20000
    calls = []
    for index in range(written):
        kind, fields = EVENTS[index % 4]
        before = clock()
        trace.emit(kind, fields)
        calls.append(clock()-before)
        if index % 500 == 499:
            settle(store, trace)
    calls.sort()
    settle(store, trace)
    losses = dict(store.losses)
    directory = store.directory
    store.close_store(clean=True)
    kept = folder_bytes(directory)
    total = kept + losses.get('rotated_bytes', 0)
    readable = sum(p.stat().st_size for p in directory.glob('readable*'))
    result.update(written_events=written,
                  call_us_median=round(calls[len(calls)//2]/1000, 2),
                  call_us_p99=round(calls[int(len(calls)*.99)]/1000, 2),
                  call_us_max=round(calls[-1]/1000, 2),
                  written_dropped=sum(v for k, v in losses.items() if 'drop' in k),
                  session_bytes_per_event=round(total/written, 1),
                  session_files=sorted({p.name.split('.')[0]+p.suffix for p in directory.iterdir()}),
                  readable_log_bytes_kept=readable,
                  rotated_files=losses.get('rotated_files', 0),
                  studio_open_log_bytes_per_event=round(folder_bytes(out/'local')/(count+written+2000+8), 1))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
