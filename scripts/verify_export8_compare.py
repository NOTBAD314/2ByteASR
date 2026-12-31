"""Check every output PTS, sampled luma/chroma and complete AAC timing and packet data."""
from fractions import Fraction
import hashlib
from itertools import zip_longest
import json
from pathlib import Path
import sys
import time

import av
import numpy as np


def audio(path):
    digest = hashlib.sha256()
    with av.open(str(path)) as mux:
        stream, = mux.streams.audio
        packets = 0
        for packet in mux.demux(stream):
            if not packet.size:
                continue
            digest.update(str((packet.pts, packet.duration)).encode())
            digest.update(bytes(packet))
            packets += 1
        info = dict(codec=stream.codec_context.name, sample_rate=stream.rate, channels=stream.channels,
                    start=stream.start_time, duration=stream.duration, time_base=str(stream.time_base),
                    packets=packets, digest=digest.hexdigest())
    digest = hashlib.sha256()
    samples = 0
    with av.open(str(path)) as mux:
        for frame in mux.decode(audio=0):
            digest.update(str((frame.pts, frame.time_base, frame.samples)).encode())
            digest.update(frame.to_ndarray().tobytes())
            samples += frame.samples
    return dict(info, decoded_samples=samples, decoded_pcm=digest.hexdigest())


def compare(reference, candidate):
    deadline = time.monotonic() + 90
    def receipt(path):
        runs = json.loads((path.parent/'timing.json').read_text(encoding='utf8'))
        return runs[int(path.stem.split('-')[0])]
    first, second = receipt(reference), receipt(candidate)
    assert all(first[key] == second[key] for key in ('settings', 'start', 'duration','ass_sha256','cues'))
    assert all(first.get(key) == second.get(key) for key in ('black_gaps', 'overlap_ms'))
    assert first['qt'] == second['qt'] == 'windows'
    base_audio, new_audio = audio(reference), audio(candidate)
    stats = dict(aac_identical=(base_audio==new_audio), reference=base_audio, new=new_audio,
                 caption_identical=first['caption_pixels_and_spans'] == second['caption_pixels_and_spans'],
                 start=first['start'], duration=first['duration'])
    with av.open(str(reference)) as before, av.open(str(candidate)) as after:
        values = []
        for mux in (before, after):
            stream, = mux.streams.video
            stream.thread_count = 4
            stream.thread_type = 'AUTO'
            assert stream.average_rate == 60
        for n, (a,b) in enumerate(zip_longest(before.decode(video=0), after.decode(video=0))):
            if n >= 3600 or time.monotonic() > deadline:
                raise TimeoutError('Only compare bounded samples')
            assert a and b and a.pts*a.time_base == b.pts*b.time_base == Fraction(n,60)
            assert a.width == b.width == 1920 and a.height == b.height == 1080
            if not n:
                stats['formats'] = [(p.format.name,p.color_range,p.colorspace) for p in (a,b)]
            left, right = (p.to_ndarray(format='yuv420p')[::4,::4] for p in (a,b))
            delta = np.abs(left.astype(np.int16)-right)
            values.append([delta[:270].mean(), delta[:43].mean(), delta[270:].mean()])
        values = np.asarray(values)
        stats.update(frames=len(values), y_captionY_uv_mean=values.mean(axis=0).tolist(),
                     maximum_mae=values.max(axis=0).tolist(), worst_frame=values.argmax(axis=0).tolist())
    print(json.dumps(stats,indent=2))
    candidate.with_suffix('.compare.json').write_text(json.dumps(stats,indent=2),encoding='utf8')
    assert stats['aac_identical'], 'AAC packets or timing changed'
    assert stats['caption_identical'], 'caption raster or timing changed'
    assert stats['frames'] == round(first['duration']*60)
    assert stats['formats'][0] == stats['formats'][1], 'format or colour metadata changed'
    assert max(stats['maximum_mae']) < 3., 'high per-frame error, inspect the worst frame'


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[3]/'tmp'
    paths = [Path(path).resolve() for path in sys.argv[1:]]
    if not all(any(p.is_relative_to(root/run/'d') for run in ('rust8','rust9')) for p in paths):
        raise ValueError('Only isolated test films')
    compare(*paths)
