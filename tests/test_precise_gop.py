"""External AVC cuts with decode reordering, repeated clips and edge seeks."""
from fractions import Fraction

import av
import numpy as np
import pytest

from twobyteasr.exports.precise_gop import render_video
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


def _make(path, rate, preset, gop):
    run_hidden_subprocess([
        str(ffmpeg_tool()), '-v', 'error', '-f', 'lavfi', '-i',
        f'testsrc2=size=320x180:rate={rate}:duration=6,'
        "drawtext=text='%{n} %{pts}':fontsize=25:fontcolor=white:box=1",
        '-c:v', 'libx264', '-preset', preset, '-g', str(gop), str(path),
    ], check=True, timeout=20, purpose='external GOP test')


def _read(path, rate):
    with av.open(str(path)) as source:
        video = source.streams.video[0]
        packets = {}
        last = None
        for packet in source.demux(video):
            if not packet.size:
                continue
            timestamp = packet.dts * packet.time_base * rate
            assert last is None or timestamp == last + 1
            last = timestamp
            packets[packet.pts * packet.time_base * rate] = bytes(packet)
        assert sorted(packets) == list(range(video.frames))
    with av.open(str(path)) as source:
        frames = []
        for frame in source.decode(video=0):
            assert frame.pts * frame.time_base * rate == len(frames)
            frames.append(frame.to_ndarray(format='gray'))
        assert len(frames) == len(packets)
    return packets, frames


@pytest.mark.parametrize('rate,preset', [
    (Fraction(30), 'medium'), (Fraction(60), 'ultrafast'),
    (Fraction(60000, 1001), 'veryfast'),
])
def test_real_external_gops(tmp_path, rate, preset):
    path = tmp_path / "录像 A's #1.mp4"
    target = tmp_path / 'cut.mp4'
    g = round(rate)
    _make(path, rate, preset, g)
    # Include a single-frame edge, nearby cuts inside a GOP and a reused GOP.
    intervals = [(g - 1, 2*g + 7), (2*g + 10, 2*g + 13), (3*g + 5, 5*g), (g, 2*g)]
    parts = [(path, float(a/rate), float(b/rate)) for a, b in intervals]
    stats = render_video(parts, target, lambda: False, None)
    wanted = [i for a, b in intervals for i in range(a, b)]
    assert stats.items() >= dict(copied_packets=3*g, encoded_frames=len(wanted)-3*g, fps=float(rate)).items()
    packets, frames = _read(path, rate)
    out, decoded = _read(target, rate)
    assert len(decoded) == len(wanted)
    for i, src in enumerate(wanted):
        if src // g in (1, 4):
            assert packets[src] == out[i]
            assert np.array_equal(frames[src], decoded[i])
        else:
            assert np.abs(frames[src].astype(float) - decoded[i]).mean() < 4
    with av.open(str(target)) as mux:
        stream = mux.streams.video[0]
        offset = 0
        for a, b in intervals:
            mux.seek(int(offset / rate / stream.time_base), stream=stream)
            frame = next(f for f in mux.decode(stream) if f.pts * rate * f.time_base >= offset)
            assert np.array_equal(frame.to_ndarray(format='gray'), decoded[offset])
            offset += b - a
    with pytest.raises(ValueError):
        render_video(parts, path, None, None)
    with pytest.raises(InterruptedError):
        render_video(parts, tmp_path/'cancel.mp4', lambda: True, None)
    with pytest.raises(ValueError):
        render_video([(path, .002, 3)], tmp_path/'offgrid.mp4', None, None)
