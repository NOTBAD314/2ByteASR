"""Decode the first AAC overlap packet even when an ISO media file is reused."""
import subprocess

import numpy as np
import pytest

from twobyteasr.playback.av_audio_decoder import AvLane, AvSourceCache
from twobyteasr.playback.audio_engine import studio_ffmpeg_path


@pytest.mark.parametrize('sample_rate', [44100, 48000])
@pytest.mark.parametrize('with_video', [False, True])
@pytest.mark.parametrize('pns', [False, True])
def test_rewind_keeps_first_attack_on_the_same_container(tmp_path, sample_rate, with_video, pns):
    pytest.importorskip('av')
    ffmpeg = studio_ffmpeg_path()
    if not ffmpeg.is_file():
        pytest.skip('Local FFmpeg not available')
    target = tmp_path / ('first.mp4' if with_video else 'first.m4a')
    command = [str(ffmpeg), '-nostdin', '-v', 'error', '-n']
    if with_video:
        command += ['-f', 'lavfi', '-i', 'color=c=black:s=160x90:r=30000/1001:d=1.6']
    command += ['-f', 'lavfi', '-i', 'aevalsrc=0.17*cos(2*PI*(610+210*t)*t)|0.18*cos(2*PI*479*t):s=48000:d=1.6']
    if with_video:
        command += ['-c:v', 'libx264', '-threads', '1']
    command += ['-ar', str(sample_rate), '-c:a', 'aac', '-b:a', '192k']
    if not pns:
        command += ['-aac_pns', '0']
    subprocess.run([*command, str(target)], timeout=20, check=True)
    cache = AvSourceCache()
    source = cache.acquire(str(target), 0)
    container = source.container
    def pull(at, duration):
        lane = AvLane(source, source_ms=at, seek_ms=None if at < 250 else at,
                      duration_ms=duration, sample_rate=48000, channels=2)
        return lane.read(48 * duration)
    try:
        truth = pull(0, 500)
        assert truth.shape == (24000, 2)
        assert pull(1210, 40).shape == (1920, 2)
        for position in (0, 1, 13, 43, 100, 249, 0):
            actual = pull(position, 80)
            expected = truth[position * 48:position * 48 + 3840]
            assert actual.shape == expected.shape
            assert source.container is container
            # Noise substitution can change individual AAC coefficients.
            # The attack, energy and clock must survive on both channels.
            for channel in range(2):
                x, y = actual[:240, channel], expected[:240, channel]
                assert np.dot(x, y) > .97 * np.dot(y, y), position
                assert np.linalg.norm(x) == pytest.approx(np.linalg.norm(y), rel=.04)
                assert np.correlate(actual[:, channel], expected[:, channel], 'full').argmax() == len(actual)-1
            if not pns:
                np.testing.assert_allclose(actual, expected, atol=2e-5, rtol=0.)
    finally:
        cache.release(source)
        cache.close_all()
    assert cache.opened == 1 and cache.idle_count() == 0
