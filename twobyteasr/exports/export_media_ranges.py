"""Index a long recording from its packets and decode only what an export uses.

``export_media._build_probe`` decodes a whole film to learn the time of every
picture. The packets of an H.264/HEVC MP4, MOV or MKV already carry those times.
This module reads them, then really decodes the start, the end and every range
that the export reads (from the keyframe before it), and compares the decoded
pictures one by one with the packet times. Anything unusual or unequal answers
None, and the caller decodes the whole film as before.
"""
from bisect import bisect_left, bisect_right
from fractions import Fraction
import json
from pathlib import Path
import time

MINIMUM_SECONDS = 60       # a short clip is decoded completely as quickly
MARGIN = Fraction(1, 2)    # seconds decoded around every used range
MERGE_GAP = 4              # seconds; decoding on is cheaper than another seek
MAXIMUM_SHARE = .7         # more than this of the film: decode it once, completely


class _Unproven(Exception):
    """The packet times could not be confirmed."""


def _packet_times(container, stream, path, check):
    """Presentation time of every picture in the stream's own ticks, ascending."""
    import numpy as np
    from .mp4_frame_clock import sample_grid
    grid = None
    if 'mov' in container.format.name.split(',') and stream.average_rate and stream.frames:
        # The sample table holds the times; no picture data is read.
        grid = sample_grid(path, Path(path).stat().st_size, stream.average_rate, stream.frames, recording=True)
    if grid is not None and Fraction(1, grid[0]) == Fraction(stream.time_base):
        return grid[1], True
    values = []
    for number, packet in enumerate(container.demux(stream)):
        if number % 64 == 0:
            check()
        if not packet.size:
            continue
        if packet.pts is None or packet.is_discard or packet.is_corrupt:
            raise _Unproven('packet without a usable time')
        values.append(packet.pts)
    points = np.array(sorted(values), dtype=np.int64)
    if len(points) < 2 or not (np.diff(points) > 0).all():
        raise _Unproven('repeated picture times')
    return points, False


def _decode(container, stream, at, check):
    from ..playback.video_decode_worker import decode_skipping_damaged
    container.seek(at, stream=stream, backward=True)
    rejected = []
    for frame in decode_skipping_damaged(container, stream, rejected):
        check()
        if frame.pts is None or rejected:
            raise _Unproven('damaged picture')
        yield frame
    if rejected:
        raise _Unproven('damaged packet')


def _checked_span(container, stream, points, first, last, check, step):
    """Decode pictures ``first..last`` and require exactly the packet times."""
    ticks = Fraction(1) / stream.time_base
    back = ticks
    while True:
        at = max(int(points[0]), int(points[first] - back))
        frames = _decode(container, stream, at, check)
        key = None
        position = None
        restart = False
        for frame in frames:
            if key is None:
                key = frame.pts
                if key > points[first] and at > points[0]:
                    restart = True
                    break
                position = bisect_left(points, key)
                if position > first:
                    raise _Unproven('no keyframe before the used range')
            # Leading pictures of an open GOP refer to the group before the seek.
            if frame.pts < key:
                continue
            if frame.is_corrupt or position >= len(points) or frame.pts != points[position]:
                raise _Unproven('decoded picture differs from its packet')
            position += 1
            step(1)
            if position > last:
                return
        if not restart:
            raise _Unproven('decoding ended early')
        back *= 4


def packet_index(ffmpeg, path, ranges, *, cancelled=None, report=None):
    """A ``MediaIndex`` proven for ``ranges`` [(lo, hi)] in seconds, or None."""
    import av
    from .export_media import MediaIndex, _check_cancel, describe
    started = time.perf_counter()
    last_report = [0.]

    def check():
        _check_cancel(cancelled)

    try:
        with av.open(path) as container:
            stream = container.streams.video[0]
            names = set(container.format.name.split(','))
            if (not names & {'mov', 'matroska'} or stream.codec_context.name not in {'h264', 'hevc'}
                    or not container.duration or container.duration < MINIMUM_SECONDS * 1_000_000):
                return None
            stream.thread_type = 'AUTO'
            stream.thread_count = 8
            origin = Fraction(container.start_time or 0, 1_000_000)
            base = Fraction(stream.time_base)
            rate = Fraction(stream.average_rate or stream.base_rate or 30)
            points, relative = _packet_times(container, stream, path, check)
            container.seek(0, stream=stream, backward=True)
            first = next(iter(_decode(container, stream, 0, check)))
            if first.is_corrupt:
                return None
            if relative:
                points = points + first.pts
            elif first.pts != points[0]:
                return None
            points = [int(value) for value in points]
            spans = [(0, min(len(points) - 1, 8)), (max(0, len(points) - 3), len(points) - 1)]
            for lo, hi in ranges:
                a = bisect_right(points, (Fraction(lo) - MARGIN + origin) / base) - 1
                b = bisect_left(points, (Fraction(hi) + MARGIN + origin) / base)
                spans.append((max(0, a), min(len(points) - 1, max(a, b))))
            merged = []
            for a, b in sorted(spans):
                if merged and a <= merged[-1][1] + MERGE_GAP * rate:
                    merged[-1][1] = max(b, merged[-1][1])
                else:
                    merged.append([a, b])
            total = sum(b - a + 1 for a, b in merged)
            if total > len(points) * MAXIMUM_SHARE:
                return None
            done = [0]

            def step(count):
                done[0] += count
                now = time.monotonic()
                if report and now - last_report[0] >= .2:
                    last_report[0] = now
                    report(min(1., done[0] / max(1, total)))
            for a, b in merged:
                _checked_span(container, stream, points, a, b, check, step)
        probe = describe(ffmpeg, path)
    except InterruptedError:
        raise
    except (_Unproven, OSError, ValueError, StopIteration, OverflowError) as reason:
        from .export_run_log import note_export
        note_export('timestamp_index_unproven', dict(path=path, reason=str(reason)[:300] or type(reason).__name__))
        return None
    if report:
        report(1.)
    return MediaIndex(path, origin, base, tuple(points), rate, json.dumps(probe), time.perf_counter() - started)
