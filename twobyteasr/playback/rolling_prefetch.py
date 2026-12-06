"""Revision-tagged source pictures and PCM, with one active and one preroll decoder."""
from __future__ import annotations

from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from threading import Event
from time import perf_counter

from .cut_preview import CutRun, PrimaryCutPreview
from .rolling_preview import AudioCursor, SAMPLE_RATE, TimelineRuns, VideoCursor
from .video_decode_worker import source_frame_identity


@dataclass(frozen=True)
class Graph:
    project: str
    revision: int
    spec: PrimaryCutPreview
    assets: tuple[str, ...]

    @classmethod
    def from_message(cls, message):
        from pathlib import Path
        rows = tuple(CutRun(**row) for row in message["runs"])
        if not rows or any(not Path(row.path).is_absolute() or not Path(row.path).is_file() for row in rows):
            raise ValueError("Preview needs readable local sources")
        spec = PrimaryCutPreview(message["track_id"], rows, int(message["duration_ms"]))
        TimelineRuns(spec)
        assets = tuple(message.get("assets") or (row.path for row in rows))
        if len(assets) != len(rows):
            raise ValueError("Invalid preview media identities")
        return cls(str(message["project_id"]), int(message["revision"]), spec, assets)


class Schedule(TimelineRuns):
    def __init__(self, graph):
        super().__init__(graph.spec)
        self.graph = graph

    def locate(self, sample):
        idx = bisect_right(self.stops, sample)
        begin = self.stops[idx-1] if idx else 0
        return idx, begin, self.stops[idx]

    def first_difference(self, other, low, high):
        """Check source mapping, stream and gain over a half-open timeline span."""
        end = min(high, self.stops[-1], other.stops[-1])
        cursor = low
        while cursor < end:
            i, a, stop = self.locate(cursor)
            j, b, next_stop = other.locate(cursor)
            l, r = self.runs[i], other.runs[j]
            if (self.graph.assets[i], l.path, l.start_ms*48-a, l.audio_stream, l.gain_db) != (
                    other.graph.assets[j], r.path, r.start_ms*48-b, r.audio_stream, r.gain_db):
                return cursor
            cursor = min(end, stop, next_stop)
        return end if end < high else None


@dataclass(frozen=True)
class Picture:
    project_id: str
    revision: int
    media_id: str
    stream_id: int
    source_pts: int
    time_base: Fraction
    project_sample: int
    frame: object


@dataclass(frozen=True)
class Sound:
    revision: int
    sample_index: int
    source_sample: int
    count: int
    pcm: object


@dataclass(frozen=True)
class Quantum:
    picture: Picture
    audio: tuple[Sound, ...]
    end: int


class _Deck:
    def __init__(self, run, media, source_sample, step, cancelled):
        self.run, self.media = run, media
        self.video = VideoCursor(run.path)
        self.audio = None
        self.first_audio = None
        try:
            target = Fraction(source_sample, 48)
            self.video.select_range(run.start_ms, None, int(target))
            self.video.at(target, run.start_ms, run.end_ms, cancelled)
            if run.audio_stream is not None:
                self.audio = AudioCursor(run.path, run.audio_stream)
                end = min(run.end_ms*48, source_sample+step)
                self.first_audio = (source_sample, self.audio.read(source_sample, end, cancelled))
        except BaseException:
            self.close()
            raise

    def close(self):
        self.video.close()
        if self.audio is not None:
            self.audio.close()

    def samples(self, first, end, cancelled):
        import numpy as np
        if self.audio is None:
            return np.zeros((2, end-first), dtype="float32")
        if self.first_audio is not None:
            start, data = self.first_audio
            stop = start+data.shape[1]
            if start <= first < stop:
                part = data[:, first-start:min(end, stop)-start]
                if end <= stop:
                    return part.copy() if self.run.gain_db else part
                return np.concatenate((part, self.audio.read(stop, end, cancelled)), axis=1)
        return self.audio.read(first, end, cancelled)


class DecoderPair:
    def __init__(self, width, height, step):
        self.width, self.height, self.step = width, height, step
        self.active = None
        self.key = None
        self.spare = None
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cut-preroll")
        self.prefetches = self.warm_cuts = self.misses = 0
        self.wait_ms = 0.

    def _discard_spare(self):
        if self.spare:
            _, stop, future = self.spare
            self.spare = None
            stop.set()
            if not future.cancel():
                try:
                    future.result().close()
                except (InterruptedError, OSError, ValueError, StopIteration):
                    pass

    def prepare(self, schedule, index, source_sample):
        run = schedule.runs[index]
        key = (schedule.graph.project, schedule.graph.assets[index], run, schedule.stops[index-1] if index else 0, source_sample)
        if self.spare and self.spare[0] == key:
            return
        self._discard_spare()
        stop = Event()
        self.spare = key, stop, self.pool.submit(_Deck, run, key[1], source_sample, self.step, stop.is_set)
        self.prefetches += 1

    def _take(self, schedule, index, source, cancelled, on_miss):
        run = schedule.runs[index]
        key = (schedule.graph.project, schedule.graph.assets[index], run, schedule.stops[index-1] if index else 0)
        if self.active is not None and self.key == key:
            return self.active
        wanted = (*key, source)
        if self.spare and self.spare[0] == wanted:
            _, _, future = self.spare
            self.spare = None
            if future.done():
                self.warm_cuts += 1
            else:
                self.misses += 1
                on_miss()
            start = perf_counter()
            deck = future.result()
            self.wait_ms += (perf_counter()-start)*1000
        else:
            self._discard_spare()
            if self.active is not None:
                self.misses += 1
                on_miss()
            deck = _Deck(run, key[1], source, self.step, cancelled)
        if self.active is not None:
            self.active.close()
        self.active, self.key = deck, key
        return deck

    def block(self, schedule, begin, cancelled, on_miss=lambda:None):
        import numpy as np
        from ..timeline.studio_track_gain import gain_amplitude
        graph = schedule.graph
        i, origin, stop = schedule.locate(begin)
        run = schedule.runs[i]
        source = run.start_ms*48+begin-origin
        deck = self._take(schedule, i, source, cancelled, on_miss)
        frame = deck.video.at(Fraction(source, 48), run.start_ms, run.end_ms, cancelled)
        pts, base = source_frame_identity(frame)
        picture = Picture(graph.project, graph.revision, graph.assets[i], deck.video.stream.index,
                        pts, base, begin, deck.video.scale(frame, self.width, self.height))
        end = min(begin+self.step, schedule.stops[-1])
        sound = []
        at = begin
        while at < end:
            j, start, limit = schedule.locate(at)
            part = schedule.runs[j]
            take = min(end, limit)
            lo = part.start_ms*48+at-start
            deck = self._take(schedule, j, lo, cancelled, on_miss)
            pcm = deck.samples(lo, lo+take-at, cancelled)
            if part.gain_db:
                pcm = np.multiply(pcm, gain_amplitude(part.gain_db), dtype=np.float32)
            sound.append(Sound(graph.revision, at, lo, take-at, pcm))
            if j+1 < len(schedule.runs) and limit-take <= max(12*self.step, SAMPLE_RATE//2):
                self.prepare(schedule, j+1, schedule.runs[j+1].start_ms*48)
            at = take
        return Quantum(picture, tuple(sound), end)

    def retarget(self, schedule, sample):
        self._discard_spare()
        if self.active is None or sample >= schedule.stops[-1]:
            return
        idx, origin, _ = schedule.locate(sample)
        run = schedule.runs[idx]
        deck = self.active
        if (run.path, run.audio_stream) != (deck.run.path, deck.run.audio_stream):
            self.reset()
            return
        source = run.start_ms*48+sample-origin
        deck.video.seek(source//48)
        deck.first_audio = None
        deck.run, deck.media = run, schedule.graph.assets[idx]
        self.key = (schedule.graph.project, deck.media, run, origin)

    def reset(self):
        self._discard_spare()
        if self.active:
            self.active.close()
            self.active = self.key = None

    def close(self):
        try:
            self.reset()
        finally:
            self.pool.shutdown(wait=True, cancel_futures=True)
