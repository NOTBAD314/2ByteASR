"""AVC transport normalization. Real media is opt-in and remains local."""
import hashlib
import json
import os
from pathlib import Path

import av
import numpy as np
import pytest

from twobyteasr.exports.avc_timing import transport_free, strip_transport, units

# Two closed High-profile configurations differing only in NAL HRD.
CONFIGS = [bytes.fromhex(
    '01640020ffe1002a67640020ac2ca5014016ec05a808080a000007d00003a981c00000'
    + rate + '00004c4b41779447c70a658001000468eb8f2cfdf8f800')
    for rate in ('16e360', '1e8480')]


def test_normalization_preserves_slice_and_decode_parameters():
    config = transport_free(CONFIGS[0])
    assert config == transport_free(CONFIGS[1])
    assert config.endswith(CONFIGS[0][-11:])
    changed_pps = bytearray(CONFIGS[0])
    changed_pps[-5] ^= 1
    assert transport_free(bytes(changed_pps)) != config
    with pytest.raises(ValueError):
        transport_free(CONFIGS[0][:12])
    slice_data = bytes.fromhex('0000000465040302')
    for delay in ('00', '08', '10', '28'):
        nal = bytes.fromhex('0601041234' + delay + '1080')
        packet = av.Packet(len(nal).to_bytes(4, 'big')+nal+slice_data)
        assert bytes(strip_transport(packet, CONFIGS[0])) == slice_data
    with pytest.raises(ValueError):
        strip_transport(av.Packet(bytes.fromhex('000000080601041234011080')+slice_data), CONFIGS[0])


def _frames(path, lo, hi):
    with av.open(str(path), timeout=4) as mux:
        stream = mux.streams.video[0]
        assert stream.average_rate == 60
        if lo:
            mux.seek(int(lo/(60*stream.time_base)), stream=stream)
        i = lo
        hashes = {}
        for packet in mux.demux(stream):
            if packet.size:
                n = packet.pts*stream.time_base*60
                assert n.denominator == 1
                hashes[int(n)] = hashlib.sha256(b''.join(
                    nal for nal in units(bytes(packet)) if nal[0] & 31 in (1,5))).digest()
            for frame in packet.decode():
                n = frame.pts*frame.time_base*60
                if n < lo:
                    continue
                assert n == i and not frame.is_corrupt
                yield hashes.pop(i), frame.to_ndarray(format='gray')
                i += 1
                if i == hi:
                    return
        assert i == hi


@pytest.mark.skipif(not os.getenv('STUDIO_NVENC_COMPARE'), reason='requires local staged clips')
@pytest.mark.parametrize('index,spans,pad', [
    (0, [(0,249000,249491), (1,251957,252500)], False),
    (1, [(1,512000,512689)], True),
    (2, [(3,12,720)], False),
    (3, [(9,12,768)], False),
])
def test_real_seams(index, spans, pad):
    folder = Path(os.environ['STUDIO_NVENC_COMPARE'])
    paths = json.loads((folder/'paths.json').read_text('utf-8-sig'))
    output = folder / ('obs.mp4' if index == 3 else f'nv{index}.mp4')
    with av.open(str(output), timeout=4) as mux:
        stream = mux.streams.video[0]
        frames = sum(hi-lo for _,lo,hi in spans) + pad
        assert stream.frames == frames
        config = stream.codec_context.extradata
        keys = [int(p.pts*stream.time_base*60) for p in mux.demux(stream) if p.is_keyframe]
        samples = {k+d for k in keys for d in (-1,0,1) if 0 <= k+d < frames} | {frames-1}
    def original():
        for p, lo, hi in spans:
            with av.open(paths[p], timeout=4) as mux:
                assert transport_free(mux.streams.video[0].codec_context.extradata) == config
            for value in _frames(paths[p], lo, hi):
                yield value
        if pad:
            yield value
    seek_hashes = {}
    copied, errors, runs = 0, [], []
    for i, ((before, a), (after, b)) in enumerate(zip(original(), _frames(output, 0, frames), strict=True)):
        if not runs or runs[-1][1] != (before == after):
            runs.append((i, before == after))
        if before == after:
            copied += 1
            assert np.array_equal(a, b)
        else:
            errors.append(np.abs(a.astype(np.int16) - b).mean())
        if i in samples:
            seek_hashes[i] = hashlib.sha256(b).digest()
    print('movie', index, frames, copied, 'runs', runs, 'edge MAE mean/max', np.mean(errors), max(errors))
    assert copied and max(errors)<8
    for i, digest in seek_hashes.items():
        frame, = _frames(output, i, i+1)
        assert hashlib.sha256(frame[1]).digest() == digest
