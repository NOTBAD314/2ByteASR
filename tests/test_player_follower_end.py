"""A follower can advance its clock only within the active source interval."""
from __future__ import annotations

import time
from fractions import Fraction

import av
import numpy as np
import pytest

from twobyteasr.playback.video_decode_pipe import VideoDecodePipe
from twobyteasr.playback.video_decode_worker import _within_cut


def test_extrapolation_respects_the_last_interior_sample():
    assert 1039 < _within_cut(dict(source_out_ms=1040), 1079.2) < 1040
    assert _within_cut(dict(source_out_ms=2767), 2766.8) == 2766.8
    assert 166000 / 60 <= _within_cut(dict(source_out_ms=2767), 2767.) < 2767.
    assert _within_cut(dict(source_out_ms=1040), 620.75) == 620.75
    assert _within_cut({}, 1079.2) == 1079.2


@pytest.mark.parametrize('rate', [.25, 2., 8.])
def test_a_late_pause_does_not_reveal_future_pixels(tmp_path, rate):
    target = tmp_path / 'colours.mov'
    with av.open(str(target), 'w') as mux:
        stream = mux.add_stream('png', rate=25)
        stream.width, stream.height, stream.pix_fmt = 64, 48, 'rgb24'
        for k in range(50):
            frame = av.VideoFrame.from_ndarray(np.full((48, 64, 3), k, 'u1'), format='rgb24')
            frame.pts, frame.time_base = k, Fraction(1, 25)
            for packet in stream.encode(frame):
                mux.mux(packet)
        for packet in stream.encode(None):
            mux.mux(packet)
    pipe = VideoDecodePipe()
    try:
        first = pipe.request(str(target), 1037, 7, False, rate, source_out_ms=1040)
        end = time.monotonic() + 7
        while pipe.snapshot()['pts_ms'] < 1000 and time.monotonic() < end:
            time.sleep(.01)
        time.sleep(.175)
        assert pipe.request(str(target), 1039, 7, True, rate, source_out_ms=1040) == first
        time.sleep(.055)
        picture = pipe.take_frame()
        assert picture is not None and picture.pts_ms == 1000 and picture.pixels[0] == 25
        assert pipe.request(str(target), 999, 7, True, rate, source_out_ms=1000) > first
    finally:
        assert pipe.close()

def test_short_last_exposure_before_exact_out_keyframe(tmp_path):
    path = tmp_path / 'tail.mov'
    with av.open(str(path), 'w', format='mov') as mux:
        video = mux.add_stream('png', rate=60)
        video.width, video.height, video.pix_fmt = 80, 44, 'rgb24'
        for i in range(172):
            frame = av.VideoFrame.from_ndarray(np.full((44,80,3), i, 'u1'), format='rgb24')
            frame.pts, frame.time_base = i, Fraction(1,60)
            for packet in video.encode(frame):
                mux.mux(packet)
        for packet in video.encode():
            mux.mux(packet)
    pipe = VideoDecodePipe()
    try:
        for token, when, expected in ((1,2766,165), (2,2767,166)):
            pipe.request(str(path),when,token,True,1.,source_out_ms=2767)
            stop = time.monotonic() + 6
            result = None
            while result is None and time.monotonic() < stop:
                result = pipe.take_frame()
                time.sleep(.005)
            assert result and result.pixels[0] == expected
    finally:
        assert pipe.close()
