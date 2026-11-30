"""Bounded, origin-decoded audio windows for the experimental rolling transport."""
from bisect import bisect_right
from dataclasses import dataclass
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock

from .cut_preview import PCM_BYTES_PER_MS, _input_stamp
from ..rendering.latest_work import LatestWork


MAX_WINDOW_BYTES = 96 * 1024 * 1024
MAX_SPANS = 128


def retained_audio_ranges(spec, project_ms, budget=MAX_WINDOW_BYTES):
    """Map one bounded playback window onto source time, then union repeated ranges."""
    window = budget // PCM_BYTES_PER_MS
    if window < 1:
        return ()
    step = max(1, window // 2)
    start = 0 if spec.duration_ms <= window else max(0,int(project_ms)) // step * step
    end = min(spec.duration_ms, start + window)
    grouped = {}
    position = 0
    for run in spec.runs:
        stop = position + run.end_ms - run.start_ms
        lo, hi = max(position, start), min(stop, end)
        if lo < hi and run.audio_stream is not None:
            route = (run.path, run.audio_stream)
            grouped.setdefault(route, []).append((run.start_ms + lo - position, run.start_ms + hi - position))
        position = stop
        if position >= end:
            break
    merged = []
    for (path, ordinal), spans in grouped.items():
        last = None
        for lo, hi in sorted(spans):
            if last is not None and lo <= last[1]:
                last[1] = max(last[1], hi)
            else:
                last = [lo, hi]
                merged.append((path, ordinal, last))
    return tuple((path, ordinal, lo, hi) for path, ordinal, (lo, hi) in merged[:MAX_SPANS])


@dataclass
class PreparedAudio:
    # Pin the directory in the reader's owning session until its subprocess exits.
    directory: TemporaryDirectory
    spans: tuple


def _write_continuous(cursor, targets, cancelled):
    """Verify the decoded sample clock from the stream origin, even in skipped ranges."""
    cursor.frames = iter(cursor.container.decode(cursor.stream))
    expected = None
    for begin, end, destination in targets:
        position = begin
        with destination.open('xb') as sink:
            while position < end:
                if cancelled.is_set():
                    raise InterruptedError("rolling audio superseded")
                if cursor.pending is None:
                    cursor._read_frame()
                    base, block = cursor.pending
                    if (expected is None and base > 0) or (expected is not None and base != expected):
                        raise ValueError("discontinuous origin audio sample clock")
                    expected = base + block.shape[1]
                base, block = cursor.pending
                if expected <= position:
                    cursor.pending = None
                    continue
                if base > position:
                    raise ValueError("no decoded sample for retained audio")
                stop = min(expected, end)
                sink.write(block[:, position-base:stop-base].T.astype('<f4',copy=False).tobytes())
                position = stop
                if position == expected:
                    cursor.pending = None


def prepare_audio(ranges, cancelled):
    from contextlib import closing
    from .rolling_preview import AudioCursor, UnsupportedStream
    if (len(ranges) > MAX_SPANS or any(lo < 0 or hi <= lo for _,_,lo,hi in ranges)
            or sum((hi-lo)*PCM_BYTES_PER_MS for _,_,lo,hi in ranges) > MAX_WINDOW_BYTES):
        raise ValueError("rolling audio window exceeds its preparation budget")
    directory = TemporaryDirectory(prefix="2byteasr-rolling-audio-", ignore_cleanup_errors=True)
    try:
        grouped = {}
        for path, ordinal, lo, hi in ranges:
            grouped.setdefault((path, ordinal), []).append((lo, hi))
        rows = []
        for (path, ordinal), spans in grouped.items():
            if cancelled.is_set():
                raise InterruptedError("rolling audio superseded")
            stamp = _input_stamp(path)
            try:
                cursor = AudioCursor(path, ordinal)
            except UnsupportedStream:
                continue
            with closing(cursor):
                if cursor.codec != "aac":
                    continue
                targets = []
                for lo, hi in spans:
                    file = Path(directory.name) / f"{len(rows)}.pcm"
                    targets.append((lo * 48, hi * 48, file))
                    rows.append(dict(source=path, ordinal=ordinal, begin=lo*48, end=hi*48,
                                     file=str(file), stamp=stamp))
                _write_continuous(cursor, targets, cancelled)
            if stamp != _input_stamp(path) or any(file.stat().st_size != (hi-lo)*8 for lo,hi,file in targets):
                raise OSError("rolling audio source changed or samples incomplete")
        if not rows or cancelled.is_set():
            directory.cleanup()
            return None
        return PreparedAudio(directory, tuple(rows))
    except BaseException:
        directory.cleanup()
        raise


class RollingAudioPreparation:
    """One decoder job, one replaceable queued plan and one published sample window."""
    def __init__(self):
        self.worker = LatestWork("rolling-audio-preparation")
        self.lock = Lock()
        self.key = None
        self.ready_key = None
        self.cancel = None
        self.ready = None
        self.closed = False

    def request(self, spec, project_ms):
        ranges = retained_audio_ranges(spec, project_ms) if spec is not None else ()
        with self.lock:
            if self.closed or ranges == self.key:
                return
            if self.cancel is not None:
                self.cancel.set()
            self.key = ranges
            self.cancel = token = Event()
        def build():
            try:
                result = prepare_audio(ranges, token) if ranges else None
            except InterruptedError:
                return
            except Exception:
                logging.getLogger(__name__).exception("Could not prepare origin-decoded rolling audio")
                return
            with self.lock:
                if not token.is_set() and not self.closed:
                    self.ready_key = ranges
                    self.ready = result
        self.worker.submit(build)

    def acquire(self):
        with self.lock:
            return self.ready if self.ready_key == self.key else None

    def close(self):
        with self.lock:
            self.closed = True
            if self.cancel is not None:
                self.cancel.set()
            self.ready = None
        self.worker.close()


class PreparedAudioReader:
    """Read only complete, validated source intervals, allowing the normal decoder on misses."""
    def __init__(self, spans):
        self.routes = {}
        for row in spans:
            self.routes.setdefault((row['source'],row['ordinal']), []).append(row)
        self.starts = {}
        for route, rows in self.routes.items():
            rows.sort(key=lambda row: row['begin'])
            self.starts[route] = [row['begin'] for row in rows]
        self.active = None
        self.stream = None

    def read(self, route, begin, end):
        rows = self.routes.get(route)
        if not rows:
            return None
        i = bisect_right(self.starts[route],begin)-1
        if i < 0 or end > rows[i]['end']:
            return None
        row = rows[i]
        try:
            if self.active is not row:
                self.close()
                if (tuple(row['stamp']) != _input_stamp(route[0]) or
                        Path(row['file']).stat().st_size != (row['end']-row['begin'])*8):
                    return None
                self.stream = open(row['file'],'rb')
                self.active = row
            offset = (begin-row['begin'])*8
            if self.stream.tell() != offset:
                self.stream.seek(offset)
            data = self.stream.read((end-begin)*8)
        except OSError:
            self.close()
            return None
        if len(data) != (end-begin)*8:
            self.close()
            return None
        import numpy
        return numpy.frombuffer(data,dtype='<f4').reshape(-1,2).T.copy()

    def close(self):
        if self.stream is not None:
            self.stream.close()
        self.stream = self.active = None
