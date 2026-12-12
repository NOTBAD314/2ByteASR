"""Subtitle retiming (2026-12-09): linear maps, FPS / two-point, and automatic sync against speech."""
import numpy as np
import pytest

from twobyteasr.subtitle_rules import subtitle_sync as ss


def _cues(count=80, seed=3, start=4000):
    rng = np.random.default_rng(seed)
    out, t = [], start
    for _ in range(count):
        t += int(rng.integers(400, 3000))
        length = int(rng.integers(700, 3500))
        out.append((t, t + length))
        t += length
    return out


def _speech_audio(intervals, *, rate=8000, seed=5, noise=0.01, total_ms=None):
    """Synthetic mono audio: noise floor, louder bursts where people speak, a few false blips."""
    rng = np.random.default_rng(seed)
    total_ms = total_ms or max(end for _s, end in intervals) + 5000
    samples = rng.normal(0, noise, int(total_ms * rate / 1000)).astype(np.float32)
    for start, end in intervals:
        a, b = int(start * rate / 1000), int(end * rate / 1000)
        samples[a:b] += rng.normal(0, 0.3, b - a).astype(np.float32)
    for _ in range(8):                                   # coughs / clicks
        at = int(rng.integers(0, samples.size - rate))
        samples[at:at + rate // 5] += 0.4
    return samples, rate


def test_linear_maps_fps_and_two_points():
    assert ss.LinearMap(1.0, 1500)(1000) == 2500
    pal = ss.fps_map(25, 23.976)
    assert pal(23_976) == 25_000
    two = ss.two_point_map(10_000, 12_000, 110_000, 116_000)
    assert two(10_000) == 12_000 and two(110_000) == 116_000
    chained = ss.LinearMap(1.0, 500).then(ss.LinearMap(2.0, 0))
    assert chained(1000) == 3000
    with pytest.raises(ValueError):
        ss.two_point_map(5000, 0, 5000, 100)
    retimed, clamped = ss.retimed([(100, 900), (2000, 3000)], ss.LinearMap(1.0, -500))
    assert retimed == [(0, 400), (1500, 2500)] and clamped == 1


def test_auto_sync_finds_a_plain_offset():
    true = _cues()
    shifted = [(s - 2350, e - 2350) for s, e in true]            # the external file is 2.35 s early
    samples, rate = _speech_audio(true)
    speech = ss.samples_activity(samples, rate)
    result = ss.estimate(speech, shifted)
    assert result.reliable, result
    assert result.mapping.scale == 1.0
    assert abs(result.mapping.offset_ms - 2350) <= 60
    assert result.score > result.baseline


def test_auto_sync_finds_a_frame_rate_change_plus_offset():
    true = _cues(count=120)
    # Captions timed for a 25 fps (PAL) release of a 23.976 fps video, then 1.2 s late.
    pal = ss.LinearMap(23.976 / 25, 1200)
    wrong = [(pal(s), pal(e)) for s, e in true]
    samples, rate = _speech_audio(true)
    result = ss.estimate(ss.samples_activity(samples, rate), wrong)
    assert result.reliable, result
    assert result.mapping.scale == pytest.approx(25 / 23.976, rel=2e-3)
    fixed = [(result.mapping(s), result.mapping(e)) for s, e in wrong]
    errors = [abs(a[0] - b[0]) for a, b in zip(fixed, true)]
    assert np.median(errors) <= 120


def test_waveform_envelope_activity_and_unrelated_audio():
    true = _cues(count=40)
    samples, rate = _speech_audio(true)
    hop = rate // 50                                             # 20 ms waveform buckets
    frames = samples[: samples.size // hop * hop].reshape(-1, hop)
    peaks = np.stack([frames.min(axis=1), frames.max(axis=1)], axis=1)
    speech = ss.waveform_activity(peaks, frame_ms=20)
    result = ss.estimate(speech, [(s + 800, e + 800) for s, e in true], detect_rate=False)
    assert abs(result.mapping.offset_ms + 800) <= 60
    other = ss.estimate(speech, _cues(count=40, seed=99))
    assert not other.reliable
    assert ss.estimate(speech, true[:2]).reason
