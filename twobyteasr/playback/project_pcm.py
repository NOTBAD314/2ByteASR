"""Sample-aligned edits into a single bounded Studio PCM ring, on its existing feeder."""
from __future__ import annotations

from collections import deque
import json
from pathlib import Path

import numpy as np

from .av_audio_decoder import AvLane


#: With more tracks than this the mix stays one lane.
MAX_LANES = 12


class ProjectPcm:
    """``by_track`` keeps the tracks apart: read() then gives (frames, tracks x channels)."""
    def __init__(self, path, cache, spec, start_ms, stop_ms, *, by_track=False):
        self.cache = cache
        self.rate = spec.sample_rate
        self.channels = spec.channels
        self.stop = self.samples(stop_ms)
        self.position = min(self.stop, self.samples(start_ms))
        self.active = []
        rows = json.loads(Path(path).with_suffix('.pcm.json').read_text(encoding='utf8'))
        names = tuple(dict.fromkeys(row[3] for row in rows)) if by_track else ()
        self.tracks = names if 1 < len(names) <= MAX_LANES else ('',)
        # Filter relative to the seek, never the advancing end of a read:
        # a short overlapping lane may fall entirely inside a single block.
        first = self.position
        self.rows = (row for row in rows if self.samples(row[1]) > first)
        self.next = next(self.rows, None)

    def samples(self, ms):
        return round(ms * self.rate / 1000)

    def close(self, broken=False):
        for _, lane, _ in self.active:
            self.cache.release(lane.source, broken=broken)
        self.active.clear()

    def read(self, count):
        """The producer runs ahead of the endpoint. One block may span several cuts."""
        start = self.position
        end = self.position = min(self.stop, start + count)
        result = np.zeros((end-start, len(self.tracks), self.channels), dtype='<f4')
        while self.next and self.samples(self.next[0]) < end:
            row = self.next
            self.next = next(self.rows, None)
            begin, stop, src, _, path, stream, *_ = row
            source = self.cache.acquire(path, stream)
            try:
                # The probe's start_ms is relative to the container, while
                # PyAV seek timestamps include the container's absolute PTS.
                raw = source.stream
                actual = max(0., (float(raw.start_time*raw.time_base)-source.start_seconds)*1000
                             if raw.start_time is not None else 0.)
                offset = float(row[7] if len(row) > 8 else 0.) or actual
                first = self.samples(begin) + max(0, self.samples(offset)-self.samples(src))
                at = max(0., src + max(0, round(start*1000/self.rate)-begin) - offset)
                # AAC/MP3 decoders need packets before the cut to fill their
                # overlap state. A seek to the exact packet introduces a
                # partial silent frame at every splice. Decode the lead once.
                lead = min(100, at)
                origin = at - lead
                if origin < 250 and source.seeks and source.stream.codec_context.name in ('aac', 'mp3', 'mp3float'):
                    # A demux seek to zero skips negative-PTS priming packets.
                    source.close()
                    source = self.cache.acquire(path, stream)
                # Seek within the real stream. Head reads instead count from
                # the first decoded sample, with the same trim in both paths.
                seek = int(origin + actual) if origin >= 250 else None
                lane = AvLane(source, source_ms=0, seek_ms=seek, duration_ms=None,
                              sample_rate=self.rate, channels=self.channels)
                skip = self.samples(at) - (self.samples(seek-actual) if seek is not None else 0)
                if skip > 0:
                    lane.read(skip)
            except Exception:
                self.cache.release(source, broken=True)
                raise
            self.active.append((row, lane, first))
        for row, lane, first in tuple(self.active):
            stop, db, envelopes = row[1], row[6], row[-1]
            a, b = max(start, first), min(end, self.samples(stop))
            block = lane.read(b-a) if b > a else ()
            if len(block):
                gain = 10. ** (db / 20.)
                if envelopes:
                    t = (np.arange(len(block)) + a) * (1000. / self.rate)
                    for e in envelopes:
                        if e['role'] == 'hold':
                            continue
                        u = np.clip((t-e['start_ms']) / max(1, e['end_ms']-e['start_ms']), 0., 1.)
                        if e['role'] == 'out':
                            u = 1. - u
                        gain = gain * (np.sin(np.pi/2*u) if e['curve'] == 'equal_power' else u)[:, None]
                place = self.tracks.index(row[3]) if len(self.tracks) > 1 else 0
                result[a-start:a-start+len(block), place] += block * gain
            if self.samples(stop) <= end:
                self.active.remove((row, lane, first))
                self.cache.release(lane.source)
        return result.reshape(end-start, len(self.tracks)*self.channels)


class LiveTempo:
    """The film's own rate in, another speed out: one pitch-preserving filter for a whole stream.

    The endpoint keeps it behind its ring. An edit then exchanges the *input* at one sample,
    as at 1x, and what both plans share sounds on with the filter's overlap history. Behind
    the decoder instead, every edit began a new filter and a new silence.
    """

    def __init__(self, rate, channels, speed):
        import av
        from fractions import Fraction
        from .audio_engine import _atempo_chain
        from .av_audio_decoder import output_layout

        self.rate, self.channels, self.speed = int(rate), int(channels), float(speed)
        self.layout = output_layout(channels)
        self.time_base = Fraction(1, self.rate)
        self.fed = self.given = self.ready = 0      # frames in, taken out, waiting
        self.limit = None                           # frames in all, once the input has ended
        self._waiting = deque()
        window = 1 << (self.rate//24 - 1).bit_length()
        #: Half a window. (Below 1x shorter blocks change the samples a little.)
        self.block = window//2
        graph = self.graph = av.filter.Graph()
        graph.threads = 1
        head = graph.add_abuffer(sample_rate=self.rate, format='flt', layout=self.layout, time_base=self.time_base)
        chain = [item.split('=', 1) for item in _atempo_chain(speed).split(',')]
        graph.link_nodes(head, *(graph.add(*item) for item in chain), graph.add('abuffersink'))
        graph.configure()
        # What the filter can hold back at most, as frames out: the window it compares, half of
        # one it joins and a block that is not full yet, for every filter of the chain.
        self.lag, step = 0., float(self.block)
        for _, value in chain:
            step /= float(value)
            self.lag = self.lag/float(value) + window/float(value) + window/2 + step + 1

    def _push(self, block):
        import av
        frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(block, dtype='<f4').reshape(1, -1), format='flt', layout=self.layout)
        frame.sample_rate = self.rate
        frame.pts, frame.time_base = self.fed, self.time_base
        self.graph.push(frame)
        self.fed += len(block)

    def _collect(self):
        import av
        while True:
            try:
                block = self.graph.pull().to_ndarray().reshape(-1, self.channels)
            except (av.error.BlockingIOError, av.error.EOFError):
                return
            self._waiting.append(block)
            self.ready += len(block)

    def push(self, block):
        if len(block):
            self._push(block)
            self._collect()

    def finish(self):
        """No more input. The end is exact: never a rounding error of the last window."""
        if self.limit is not None:
            return
        limit = round(self.fed / self.speed)
        # The filter needs overlap past the last sample, especially at 8x.
        for start in range(0, round(self.rate * .75), 4096):
            self._push(np.zeros((min(4096, round(self.rate * .75)-start), self.channels), dtype='<f4'))
        self.graph.push(None)
        self._collect()
        self.limit = limit
        spare = self.given + self.ready - limit
        if spare < 0:
            self._waiting.append(np.zeros((-spare, self.channels), dtype='<f4'))
        while spare > 0:
            last = self._waiting.pop()
            if len(last) > spare:
                self._waiting.append(last[:-spare])
            spare -= min(spare, len(last))
        self.ready = limit - self.given

    def sure(self, more=0, *, ends=False):
        """Frames that can certainly be taken after ``more`` further frames in; exact when these are the last.

        (For input in blocks of ``block``: the filter gives its output in pieces as long as those it got.)
        """
        if self.limit is None:
            whole = (self.fed + more) / self.speed
            return max(self.ready, round(whole) - self.given if ends else int(whole - self.lag) - self.given)
        return self.ready

    def take(self, count):
        out = []
        count = min(count, self.ready)
        self.ready -= count
        self.given += count
        while count:
            block = self._waiting.popleft()
            if len(block) > count:
                self._waiting.appendleft(block[count:])
                block = block[:count]
            out.append(block)
            count -= len(block)
        return np.concatenate(out) if out else np.empty((0, self.channels), dtype='<f4')


class TempoPcm:
    """The entire project playback epoch at another speed, read like its source.

    Crossfades and stream delays are mixed at source rate before the filter.
    Only a user rate change or a seek replaces the filter's overlap history.
    """
    def __init__(self, source, speed):
        self.source = source
        self.tempo = LiveTempo(source.rate, source.channels, speed)

    def read(self, count):
        while self.tempo.ready < count and self.tempo.limit is None:
            block = self.source.read(4096)
            if len(block):
                self.tempo.push(block)
            else:
                self.tempo.finish()
        return self.tempo.take(count)
