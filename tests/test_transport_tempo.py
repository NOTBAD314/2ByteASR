"""Digital delivery through the production decoder, tempo stream and output ring."""
from __future__ import annotations

from io import BytesIO
from threading import Event

import numpy as np
import pytest
from PySide6.QtMultimedia import QAudioFormat

from twobyteasr.playback.audio_engine import AudioOutputSpec, _PcmRingDevice, _preview_mix_input
from twobyteasr.playback.transport_tempo import TransportReader, TransportWindow, window_for


def markers(sample_rate=48000, seed=27105):
    rng = np.random.default_rng(seed)
    positions = [168, 465, 793, 1216, 1699, 2120]
    x = np.zeros(round(2.4 * sample_rate), '<f4')
    n = round(.01 * sample_rate)
    for ms in positions:
        k = round(ms * sample_rate / 1000)
        x[k:k+n] = rng.normal(0, .16, n) * np.hanning(n)
    time = np.arange(len(x)) / sample_rate
    bed = [.12 * f(2 * np.pi * hz * time) for f, hz in [(np.sin, 701), (np.cos, 730)]]
    return positions, np.column_stack((x, x, *bed, -x, -x)).astype('<f4')


def collect(reader, width, n=613):
    pieces = []
    while part := reader.read(n * width * 4):
        pieces.append(part)
    return np.frombuffer(b''.join(pieces), '<f4').reshape(-1, width)


@pytest.mark.parametrize('speed', [.25, .5, .75, 1.25, 1.5, 2., 4., 8.])
@pytest.mark.parametrize('sr', [44100, 48000])
def test_short_noise_survives_six_channel_delivery(sr, speed):
    times, stereo = markers(sr)
    reader = TransportReader(BytesIO(stereo.tobytes()), TransportWindow(speed, 6, len(stereo), 2, sr), Event())
    pcm = collect(reader, 6)
    assert len(pcm) == round(len(stereo) / speed)
    assert np.isfinite(pcm).all()
    np.testing.assert_array_equal(pcm[:, :2], -pcm[:, -2:])
    spec = AudioOutputSpec(sr, 2, QAudioFormat.SampleFormat.Float, 4, 'f32le')
    ring = _PcmRingDevice(sample_format=spec.sample_format)
    parts = []
    try:
        gen = ring.reset_stream()
        ring.configure_mix(('click', 'bed', 'inverse'), spec, (1., 0., 0.))
        ring.publish_enabled = True
        for j in range(0, len(pcm), 973):
            assert ring.append(pcm[j:j+973].tobytes(), gen, Event(), source_start_ms=0)
            parts.append(ring.readData(973 * 8))
        assert ring.starvation_episodes == 0
        assert ring.produced_bytes == ring.consumed_bytes == len(pcm) * 8
        assert ring.reset_stream() != gen
        assert not ring.readData(480 * 8)
    finally:
        ring.close()
    selected = np.frombuffer(b''.join(parts), '<f4').reshape(-1, 2)[:, 0]
    np.testing.assert_array_equal(selected, pcm[:, 0])
    for ms in times:
        tick = (ms + 5) * sr / (speed * 1000)
        w = int(min(85, 118 / speed) * sr / 1000)
        a, b = max(0, round(tick)-w), min(len(pcm), round(tick)+w)
        energy = selected[a:b].astype(float) ** 2
        start = round(ms * sr / 1000)
        reference = (stereo[start:start+round(sr*.01), 0].astype(float)**2).sum()
        assert .6 < energy.sum() * speed / reference < 1.45
        assert abs(np.arange(a, b) @ energy / energy.sum() - tick) < .002 * sr
    for lane, expected in ((2, 701), (3, 730)):
        tone = pcm[512:-512, lane]
        # Resolve the spectral peak independently of the shortened output duration.
        peak = np.argmax(abs(np.fft.rfft(tone * np.hanning(len(tone)), 4*len(tone))))
        assert abs(peak * sr / (4*len(tone)) - expected) < 1.


class Fragmented(BytesIO):
    def read(self, count):
        return super().read(min(count, 79))


@pytest.mark.parametrize('speed', [.25, 1.001, 1.37, 3.5, 4.1, 8.])
@pytest.mark.parametrize('frames', [0, 1, 191, 1441, 12113])
def test_no_partial_frame_repetition_on_eof_or_seek(speed, frames):
    data = np.random.default_rng(83).normal(0., .04, (frames, 2)).astype('<f4')
    win = TransportWindow(speed, 2, 23000)
    a = collect(TransportReader(Fragmented(data.tobytes()), win, Event()), 2)
    b = collect(TransportReader(BytesIO(data.tobytes()), win, Event()), 2, 275)
    assert len(a) == round(frames / speed)
    np.testing.assert_array_equal(a, b)
    stop = Event()
    stream = TransportReader(BytesIO(data.tobytes()), win, stop)
    stream.read(8)
    stop.set()
    assert stream.read(480*8) == b''


def test_partial_input_fails_and_misaligned_pulls_are_refused():
    reader = TransportReader(BytesIO(b'x' * 17), TransportWindow(2., 2, None), Event())
    with pytest.raises(ValueError, match='whole|complete'):
        reader.read(15)
    with pytest.raises(ValueError, match='Truncated'):
        reader.read(16)


@pytest.mark.parametrize('clip,monitor', [(2., 2.), (4., .5), (.5, .5), (.125, 2.), (1.5, 1.25)])
def test_clip_and_transport_are_combined_exactly_once(clip, monitor):
    lanes = [dict(source_path='example.wav', source_ms=0, source_out_ms=n, playback_rate=clip)
             for n in (1200, 1500)]
    spec = AudioOutputSpec(48000, 2, QAudioFormat.SampleFormat.Int16, 2, 's16le')
    cmd, win = _preview_mix_input('ffmpeg', lanes, monitor, spec, None)
    assert win.speed == clip * monitor and win.samples == 72000
    graph = cmd[cmd.index('-filter_complex') + 1]
    assert 'atempo=' not in graph and 'rubberband=' not in graph
    assert window_for(lanes, spec, 1. / clip) is None
    lanes[-1]['playback_rate'] = 3.
    assert window_for(lanes, spec, monitor) is None
    lanes[-1]['playback_rate'] = clip
    lanes[-1]['effects'] = {'playbackPitchV1': {'mode': 'natural'}}
    assert window_for(lanes, spec, monitor) is None


@pytest.mark.parametrize('speed', [.25, .5, .75, 1.25, 1.5, 2., 4., 8.])
def test_short_attack_in_the_same_stereo_pair_as_a_continuous_bed(speed):
    sr = 48000
    t = np.arange(91200) / sr
    signal = np.zeros_like(t)
    stamps = [69,191,446,640,816,1000,1333,1555,1769]
    rng = np.random.default_rng(7329)
    for i, ms in enumerate(stamps):
        local = np.arange(480) / sr
        burst = np.sin(2*np.pi*local*(3987 + (i%5-2)*13000*local) + rng.random()*6)
        signal[ms*48:ms*48+480] = .18*burst*np.hanning(480)
    bed = .19*np.sin(2*np.pi*181*t) + .08*np.cos(2*np.pi*433*t)
    combined = np.column_stack((bed+signal, .87*bed-signal)).astype('<f4')
    reader = TransportReader(BytesIO(combined.tobytes()), TransportWindow(speed,2,len(t)), Event())
    out = collect(reader, 2)
    # Independently remove the two guide tones before counting attacks.
    f = np.fft.rfftfreq(len(out), 1/sr)
    y = np.fft.irfft(np.fft.rfft(out[:,0])*np.clip((f-3000)/300,0,1)*np.clip((5000-f)/300,0,1), n=len(out))
    for ms in stamps:
        i = (ms+5)*48 / speed
        radius = int(2100 / speed)
        a,b = round(i)-radius, round(i)+radius
        energy = y[a:b]**2
        power = energy.sum() * speed / np.sum(signal[ms*48:ms*48+480]**2)
        assert .4 < power < 2.
        assert abs(energy @ np.arange(a,b)/energy.sum() - i) < 96


def test_near_full_scale_stereo_limiter_does_not_change_the_polarity():
    u = np.arange(48000)/48000.
    x = .99*np.sin(2*np.pi*(375+145*u)*u)
    data = np.column_stack((x,-x)).astype('<f4')
    reader = TransportReader(BytesIO(data.tobytes()),TransportWindow(4.,2,len(x)),Event())
    y = collect(reader,2)
    np.testing.assert_array_equal(y[:,0],-y[:,1])
    assert .7 < abs(y).max() < .981

@pytest.mark.parametrize('speed',[.25, 2., 4., 8.])
@pytest.mark.parametrize('sr',[44100, 48000])
def test_related_stereo_bass_survives_mono_while_unrelated_channels_stay_separate(sr, speed):
    # Two correlated stereo inputs in the same stem are not identical.
    # Their small differences must not evolve into alternating cancellation.
    freqs = np.array([56., 102., 179., 264., 377., 493.])
    t = np.arange(round(sr*2.4)) / sr
    phase = np.random.default_rng(7719081).uniform(0, 2*np.pi, len(freqs))
    waves = np.sin(2*np.pi*t[:,None]*freqs + phase)
    dry = np.column_stack((waves @ [.034,.063,.08,.055,.04,.03],
                           waves @ [.031,.070,.082,.052,.04,.03],
                           .1*np.sin(2*np.pi*701*t), .1*np.cos(2*np.pi*730*t)))
    signal = dry.astype('<f4')
    spec = TransportWindow(speed, 4, len(t), lane_width=2, sample_rate=sr)
    out = collect(TransportReader(BytesIO(signal.tobytes()), spec, Event()), 4)
    assert abs(np.corrcoef(out[:,0],out[:,1])[0,1] - np.corrcoef(dry[:,0],dry[:,1])[0,1]) < .035
    assert len(out)==round(len(dry)/speed) and np.isfinite(out).all()
    for samples, tones in [(out[:,:2].mean(1),freqs), (out[:,2],[701.]), (out[:,3],[730.])]:
        N = max(524288,len(samples))
        hz = np.fft.rfftfreq(N,1/sr)
        mag = np.abs(np.fft.rfft(np.hanning(len(samples))*samples,N))/len(samples)
        for f in tones:
            band = np.flatnonzero(abs(hz-f)<16.)
            peak = band[np.argmax(mag[band])]
            assert abs(hz[peak]-f)<1., (f,hz[peak])
            assert mag[peak]>.003


@pytest.mark.parametrize('rate',[8000,16000,24000,32000,96000,192000])
def test_render_clock_is_stable_across_common_input_rates(rate):
    t = np.arange(rate//2) / rate
    dry = .1*np.sin(2*np.pi*t*430)
    signal = dry.astype('<f4').tobytes()
    win = TransportWindow(2., 1, len(t), lane_width=1, sample_rate=rate)
    out = collect(TransportReader(BytesIO(signal),win,Event()),1)[:,0]
    assert len(out)==rate//4 and np.isfinite(out).all()
    n = len(out)*8
    peak = np.argmax(abs(np.fft.rfft(out*np.hanning(len(out)),n)))
    assert abs(peak*rate/n-430.) < 1.5


@pytest.mark.parametrize('count', [1, 1737, 44129])
def test_filter_bank_is_complementary_and_never_reads_the_next_clip(count):
    from twobyteasr.playback.transport_tempo import _FilterBank

    raw = np.random.default_rng(4315).normal(0, .04, (count,2)).astype('<f4')
    sentinel = np.ones((5000,2), dtype='<f4')
    stream = BytesIO(raw.tobytes()+sentinel.tobytes())
    bank = _FilterBank(stream, TransportWindow(2.,2,count,sample_rate=44100), Event(), 4)
    high, low, original = (bank.band(i) for i in range(3))
    a, b, c = [], [], []
    while True:
        x = high.read(4096)
        y = low.read(1024)
        z = original.read(4096)
        if not x:
            assert not y and not z
            break
        assert len(z)==len(x)
        a.append(x)
        b.append(y)
        c.append(z)
    assert b''.join(c)==raw.tobytes() and stream.tell()==count*8
    upper = np.frombuffer(b''.join(a), '<f4').reshape(-1,2)
    bass = np.frombuffer(b''.join(b), '<f4').reshape(-1,2)
    np.testing.assert_allclose((upper[::4]+bass), raw[::4], atol=2.e-7, rtol=0)
