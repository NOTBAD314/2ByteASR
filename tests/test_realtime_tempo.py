"""Contract checks for both fixed-rate implementations, without a physical audio sink."""
from io import BytesIO
from threading import Event

import numpy as np
import pytest

from twobyteasr.playback import native_tempo
from twobyteasr.playback.transport_tempo import TransportReader, TransportWindow


def _read(source, rate, sr=48000, block=973):
    stream = BytesIO(source.astype('<f4').tobytes())
    width = source.shape[1]
    reader = TransportReader(stream, TransportWindow(rate, width, len(source), 2, sr), Event())
    packed = bytearray()
    while packet := reader.read(block * width * 4):
        packed.extend(packet)
    assert not reader.read(width * 4)
    assert stream.tell() == source.size * 4
    result = np.frombuffer(packed, '<f4').reshape(-1, width)
    assert result.shape == (round(len(source) / rate), width)
    assert np.isfinite(result).all()
    return result, reader.native


@pytest.mark.parametrize('rate', [.5, 2., 4., 8.])
def test_simultaneous_close_carriers_on_only_one_channel(rate):
    t = np.arange(115200) / 48000
    x = .12 * (np.sin(2*np.pi*701*t) + np.cos(2*np.pi*730*t))
    data = np.zeros((len(t), 6), '<f4')
    data[:, 3] = x
    out, accelerated = _read(data, rate)
    assert accelerated is (native_tempo.library() is not None)
    assert np.count_nonzero(out[:, [0, 1, 2, 4, 5]]) == 0
    n = 4 * len(out)
    spectrum = abs(np.fft.rfft(out[:, 3] * np.hanning(len(out)), n))
    frequencies = np.fft.rfftfreq(n, 1/48000)
    for hz in (701, 730):
        band = abs(frequencies - hz) < 14
        assert abs(frequencies[band][np.argmax(spectrum[band])] - hz) < 1.6
        assert np.max(spectrum[band]) > .006 * len(out)


@pytest.mark.parametrize('sr,channels,rate', [
    (44100, 2, .25), (48000, 4, 1.25), (44100, 6, 3.75),
    (48000, 8, 8.), (48000, 6, 2.), (44100, 4, .1),
])
def test_discrete_lanes_equivalent_energy_across_backends(monkeypatch, sr, channels, rate):
    rng = np.random.default_rng(487252)
    data = rng.normal(0., .04, (14031, channels)).astype('<f4')
    data[::3] = 0
    data[:, 1] = data[:, 0]
    if channels >= 4:
        data[:, 2:4] = -data[:, :2]
    first, accelerated = _read(data, rate, sr, 911)
    assert accelerated is (native_tempo.library() is not None)
    if channels >= 4:
        np.testing.assert_array_equal(first[:, :2], -first[:, 2:4])
    np.testing.assert_array_equal(first[:, 0], first[:, 1])
    more, _ = _read(data, rate, sr, 139)
    np.testing.assert_array_equal(first, more)
    monkeypatch.setattr(native_tempo, 'library', lambda: None)
    other, used = _read(data, rate, sr, 151)
    assert not used
    # Compare RMS, not phase-ambiguous near-zero FFT bins.
    ref = np.linalg.norm(other, axis=0)
    np.testing.assert_allclose(np.linalg.norm(first, axis=0), ref, rtol=.005, atol=1e-6)
    assert np.linalg.norm(first - other) < .02 * np.linalg.norm(other)


@pytest.mark.parametrize('count', [0, 1, 7, 37, 227, 3327, 3328, 3329, 49981])
def test_small_silent_endpoints_no_residue(count):
    source = np.zeros((count, 6), '<f4')
    out, _ = _read(source, 8.)
    assert not np.any(out)


def test_partial_generation_does_not_cross_cancel():
    source = np.zeros((79000, 6), '<f4')
    source[400:881] = .2
    stop = Event()
    reader = TransportReader(BytesIO(source.tobytes()), TransportWindow(2., 6, len(source)), stop)
    assert len(reader.read(24)) == 24
    stop.set()
    assert reader.read(24*32) == b''
    out, _ = _read(np.zeros_like(source[:7777]), 2.)
    assert not np.any(out)


def test_bad_build_record_is_never_loaded(tmp_path, monkeypatch):
    fake = tmp_path / 'artifacts'
    fake.mkdir()
    (fake/'tb_tempo.json').write_text('{}', encoding='utf8')
    (fake/'tb_tempo.dll').write_bytes(b'not a numerical library')
    monkeypatch.setattr(native_tempo.ctypes, 'CDLL', lambda *a, **k: pytest.fail('Invalid build was loaded'))
    with pytest.raises(ValueError):
        native_tempo._open(tmp_path)


def test_fallback_for_unaccelerated_rate():
    data = np.zeros((6107, 2), '<f4')
    out, active = _read(data, 1.25, 96000)
    assert not active and not np.any(out)


@pytest.mark.parametrize('mode', ['cancel', 'known_length'])
def test_retaining_readers_does_not_pin_native_slots(monkeypatch, mode):
    lib = native_tempo.library()
    if lib is None:
        pytest.skip('Build native/tb_tempo to check retention across C calls')
    live = set()

    class Tracked:
        def tb_tempo_new(self, rate, channels):
            key = lib.tb_tempo_new(rate, channels)
            live.add(key)
            return key

        def tb_tempo_free(self, key):
            live.remove(key)
            lib.tb_tempo_free(key)

        def tb_tempo_feed(self, *args):
            return lib.tb_tempo_feed(*args)

    monkeypatch.setattr(native_tempo, 'library', Tracked)
    kept = []
    for _ in range(3):
        stop = Event()
        reader = TransportReader(BytesIO(bytes(18002*8)), TransportWindow(2., 2, 18002), stop)
        assert reader.native
        kept.append(reader)
        if mode == 'cancel':
            assert len(reader.read(8)) == 8
            stop.set()
            assert reader.read(8) == b''
        else:
            assert len(reader.read(9001*8)) == 9001*8
        assert not live


def test_native_capacity_refusal_falls_back_before_source_read(monkeypatch):
    class Busy:
        def tb_tempo_new(self, speed, channels):
            return 0

    rng = np.random.default_rng(205)
    src = rng.normal(0, .03, (16385, 2)).astype('<f4')
    monkeypatch.setattr(native_tempo, 'library', Busy)
    got, used = _read(src, 3.)
    assert not used
    monkeypatch.setattr(native_tempo, 'library', lambda: None)
    expected, _ = _read(src, 3.)
    np.testing.assert_array_equal(got, expected)
