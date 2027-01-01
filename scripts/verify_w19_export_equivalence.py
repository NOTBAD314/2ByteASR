"""Compare every timed packet and every decoded Y, U and V byte in two local p2 exports."""
from __future__ import annotations

import argparse
from itertools import zip_longest
import json
from pathlib import Path
from time import monotonic


def verify(left, right, count, output):
    import av
    import numpy as np

    def packets(file, kind):
        with av.open(str(file), timeout=20) as container:
            stream, = getattr(container.streams, kind)
            for packet in container.demux(stream):
                if packet.size:
                    yield (packet.pts, packet.dts, packet.duration, str(packet.time_base),
                           packet.is_keyframe, bytes(packet))

    def frames(file):
        with av.open(str(file), timeout=20) as container:
            stream, = container.streams.video
            stream.thread_count = 8
            stream.thread_type = 'FRAME'
            yield from container.decode(stream)

    def pixels(plane):
        # FFmpeg pads rows to alignment; only the active picture is meaningful.
        return np.ndarray((plane.height, plane.width), dtype=np.uint8, buffer=plane,
                          strides=(plane.line_size, 1))

    start = monotonic()
    result = dict(reference=str(left), candidate=str(right), expected=count, frames=0)
    for kind in ('audio', 'video'):
        n = differences = 0
        for n, (a, b) in enumerate(zip_longest(packets(left, kind), packets(right, kind)), 1):
            if a != b:
                differences += 1
                result.setdefault('first_packet_difference_'+kind, n-1)
        result[kind+'_packets'] = n
        result[kind+'_differences'] = differences
        print(kind, n, 'differences', differences, flush=True)
    result.update(pixel_differences=0, timing_differences=0)
    for index, (a, b) in enumerate(zip_longest(frames(left), frames(right))):
        if a is None or b is None:
            raise AssertionError(f'different frame counts at {index}')
        if (a.format.name, a.width, a.height) != ('yuv420p', 1920, 1080) or (
                b.format.name, b.width, b.height) != ('yuv420p', 1920, 1080):
            raise AssertionError('wrong decoded format')
        if a.pts*a.time_base*60 != index or b.pts*b.time_base*60 != index or a.duration*a.time_base != b.duration*b.time_base:
            result['timing_differences'] += 1
            result.setdefault('first_timing_difference', index)
        if any(not np.array_equal(pixels(x), pixels(y)) for x, y in zip(a.planes, b.planes)):
            result['pixel_differences'] += 1
            result.setdefault('first_pixel_difference', index)
        result['frames'] += 1
        if (index+1) % 6000 == 0:
            print(index+1, 'frames checked', round(monotonic()-start, 1), 's', flush=True)
    result['seconds'] = round(monotonic()-start, 3)
    result['ok'] = (result['frames'] == result['video_packets'] == count and result['audio_packets'] > 0
                    and not any(result[k] for k in ('audio_differences', 'timing_differences', 'pixel_differences')))
    output.write_text(json.dumps(result, indent=2), 'utf8')
    print(result, flush=True)
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('left', type=Path)
    p.add_argument('right', type=Path)
    p.add_argument('--frames', type=int, default=75600)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    raise SystemExit(verify(args.left, args.right, args.frames, args.out))
