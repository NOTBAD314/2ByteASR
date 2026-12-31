from fractions import Fraction as F
import io
from threading import Event

import numpy as np
import pytest

from twobyteasr.timeline.continuous_clock import ContinuousClock
from twobyteasr.playback.transport_tempo import TransportReader, TransportWindow
from tests.test_transport_tempo import collect, markers


@pytest.mark.parametrize('shape', ['linear', 'smooth'])
@pytest.mark.parametrize('start,end', [('.125', '8'), ('.25', '4'), ('1.75', '.5'), ('4', '1'), ('.5', '2'), ('1', '1')])
def test_inverse_window_and_audio_closure(shape, start, end):
    clock = ContinuousClock(6006, start, end, shape)
    assert clock.source(0) == clock.project(0) == 0
    assert clock.source(clock.duration) == 6006
    assert clock.project(6006) == clock.duration
    prev = -1
    for i in range(65):
        tick = F(i * clock.duration, 64)
        media = clock.source(tick)
        assert media > prev
        assert abs(clock.project(media) - tick) <= F(1, 10**9)
        prev = media
    q = clock.duration // 3
    cut = clock.window(q, 2*q)
    for t in (0, F(1001, 30), q):
        assert cut.source(t) == clock.source(t + q)
        assert abs(cut.inverse(cut.source(t)).point() - t) < F(1, 10**8)
    for sr in (44100, 48000):
        audio = clock.samples(sr)
        x = np.linspace(0, audio.count, 201, dtype=int)
        y = audio.centers(x)
        assert y[0] == 0 and y[-1] == audio.input_count and np.all(np.diff(y)>0)
        assert audio.output_frames(y[-1]) == audio.count
        if sr == 48000:
            for off, center in zip(x, y):
                assert abs(F(int(center)) - 48*clock.source(F(int(off), 48))) <= F(50001, 100000)


@pytest.mark.parametrize('a,b', [(0,2), ('nan', 2), (True, .5), (1, 9), (1, -1), (.124, 1)])
def test_invalid_endpoint_is_rejected(a, b):
    with pytest.raises(ValueError):
        ContinuousClock(1000, a, b, 'linear')


@pytest.mark.parametrize('a,b', [(.25, 1.75), (2., .5), (1., 4.), (.5, 8.), (8., .25), (1.,8.), (8.,1.)])
@pytest.mark.parametrize('shape', ['linear', 'smooth'])
def test_audio_traces_the_curve_instead_of_the_average_speed(a, b, shape):
    clock = ContinuousClock(2400, a, b, shape)
    markers_ms, data = markers()
    sample_clock = clock.samples(48000)
    win = TransportWindow(2400 / clock.duration, 6, len(data))
    def render(size):
        return collect(TransportReader(io.BytesIO(data.tobytes()), win, Event(), clock=sample_clock), 6, size)
    y = render(853)
    np.testing.assert_array_equal(y, render(419))
    assert len(y) == 48 * clock.duration
    np.testing.assert_array_equal(y[:, :2], -y[:, 4:])
    marks = [float(clock.project(m+5)) for m in markers_ms]
    assert max(abs(t-(m+5)*clock.duration/2400) for t,m in zip(marks,markers_ms)) > 30
    for i,t in enumerate(marks):
        lo = max(0, round((t-50)*48), round((t+marks[i-1])*24) if i else 0)
        hi = min(len(y), round((t+50)*48), round((t+marks[i+1])*24) if i+1 < len(marks) else len(y))
        e = y[lo:hi,0].astype(float)**2
        assert e.sum() > .05
        assert abs(float(e@np.arange(lo,hi)/e.sum())/48 - t) < 2.
    for section in np.array_split(y[:,2],3):
        # Independent phase check in the first, middle and last third.
        peak = np.argmax(abs(np.fft.rfft(section * np.hanning(len(section)), 131072)))
        assert abs(48000*peak/131072-701) < 1.5


@pytest.mark.parametrize('shape', ['linear', 'smooth'])
@pytest.mark.parametrize('duration,low,high', [(6006, .25, 8.), (21600000, 8., .125)])
def test_picture_pts_rounds_the_inverse_once_even_at_half_ticks(shape,duration,low,high):
    clock = ContinuousClock(duration,low,high,shape)
    for tick in (0, 1, 2399, 2400, 5001, clock.duration*1200-1):
        middle = F(2*tick+1,2400)
        source = clock.source(middle)
        assert clock.presentation_tick(source,1200)==round(middle*1200)
        assert clock.presentation_tick(source-F(1,10**9),1200)==tick
        assert clock.presentation_tick(source+F(1,10**9),1200)==tick+1
    assert clock.presentation_tick(duration,1200)==1200*clock.duration
    with pytest.raises(ValueError):
        clock.presentation_tick(-1,1200)
    with pytest.raises(ValueError):
        clock.presentation_tick(0,0)
