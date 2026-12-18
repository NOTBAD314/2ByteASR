"""Sample-aligned edits into a single bounded Studio PCM ring, on its existing feeder."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .av_audio_decoder import AvLane


class ProjectPcm:
    def __init__(self, path, cache, spec, start_ms, stop_ms):
        self.cache = cache
        self.rate = spec.sample_rate
        self.channels = spec.channels
        self.stop = self.samples(stop_ms)
        self.position = min(self.stop, self.samples(start_ms))
        self.active = []
        rows = json.loads(Path(path).with_suffix('.pcm.json').read_text(encoding='utf8'))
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
        result = np.zeros((end-start, self.channels), dtype='<f4')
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
                result[a-start:a-start+len(block)] += block * gain
            if self.samples(stop) <= end:
                self.active.remove((row, lane, first))
                self.cache.release(lane.source)
        return result


class TempoPcm:
    """One pitch-preserving filter graph for the entire project playback epoch.

    Crossfades and stream delays are mixed at source rate before the graph.
    Only a user rate change or a seek replaces the filter's overlap history.
    """
    def __init__(self, source, speed):
        import av
        from fractions import Fraction
        from .audio_engine import _atempo_chain
        from .av_audio_decoder import output_layout

        self.source = source
        self.layout = output_layout(source.channels)
        self.remaining = round((source.stop-source.position) / speed)
        self.time_base = Fraction(1, source.rate)
        self.pts = 0
        self.flushed = False
        # atempo needs overlap past the last input sample, especially at
        # 8x. Feed bounded right padding, then trim at the exact output count.
        self.padding = round(source.rate * .75)
        self.pending = np.empty((0, source.channels), dtype='<f4')
        graph = self.graph = av.filter.Graph()
        graph.threads = 1
        head = graph.add_abuffer(sample_rate=source.rate, format='flt', layout=self.layout,
                                 time_base=self.time_base)
        filters = [graph.add(*item.split('=', 1)) for item in _atempo_chain(speed).split(',')]
        graph.link_nodes(head, *filters, graph.add('abuffersink'))
        graph.configure()

    def read(self, count):
        import av
        size = min(count, self.remaining)
        data = np.empty((size, self.source.channels), dtype='<f4')
        offset = 0
        while offset < size:
            if len(self.pending):
                take = min(size-offset, len(self.pending))
                data[offset:offset+take] = self.pending[:take]
                self.pending = self.pending[take:]
                offset += take
                continue
            try:
                frame = self.graph.pull()
            except av.error.BlockingIOError:
                block = self.source.read(4096)
                if not len(block) and self.padding:
                    n = min(4096, self.padding)
                    self.padding -= n
                    block = np.zeros((n, self.source.channels), dtype='<f4')
                if not len(block):
                    if self.flushed:
                        raise RuntimeError('tempo graph requested input after flush')
                    self.flushed = True
                    self.graph.push(None)
                    continue
                frame = av.AudioFrame.from_ndarray(block.reshape(1,-1), format='flt', layout=self.layout)
                frame.sample_rate = self.source.rate
                frame.pts, frame.time_base = self.pts, self.time_base
                self.pts += len(block)
                self.graph.push(frame)
            except av.error.EOFError:
                # atempo rounds the last overlap window. Only pad the tail,
                # never accumulate rounding error at the individual edits.
                data[offset:] = 0
                break
            else:
                self.pending = frame.to_ndarray().reshape(-1, self.source.channels)
        self.remaining -= size
        return data
