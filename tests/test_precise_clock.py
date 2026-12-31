"""Decoded frame IDs on the production full-render and packet paths."""
from fractions import Fraction
from math import ceil, floor
import shutil

import av
import numpy as np
import pytest

from tests.test_precise_delivery import job_for
from twobyteasr.exports.precise_clock import aligned_stamp, quantize
from twobyteasr.exports.studio_render import run_render_job
from twobyteasr.system.processes import run_hidden_subprocess


def frame_ids(movie):
    with av.open(str(movie)) as mux:
        return [sum(int(sample > 128) << n for n, sample in enumerate(
                    f.to_ndarray(format='gray')[40, 16::32]))
                for f in mux.decode(video=0)]


def stored(ms, rate):
    """The frame edge a whole millisecond was rounded from, in milliseconds; any other instant as it is."""
    edge = round(ms*rate/1000)*1000/rate
    return edge if abs(edge-ms) <= Fraction(1, 2) else Fraction(ms)


def make(path, rate, *, options=()):
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('ffmpeg required')
    # Ten high-contrast binary cells encode an independent source frame number.
    count = ceil(rate * 6)
    bits = (np.arange(count)[:, None] >> np.arange(10) & 1).astype('uint8')
    raw = np.repeat(np.repeat((bits * 220 + 16)[:, None, :], 32, axis=2), 180, axis=1)
    run_hidden_subprocess([ffmpeg, '-v', 'error', '-f', 'rawvideo', '-pixel_format', 'gray',
        '-s', '320x180', '-framerate', str(rate), '-i', '-', '-vf', 'setsar=1,format=yuv420p',
        '-c:v', 'libx264', '-preset', 'veryfast', '-g', str(round(rate)), '-sc_threshold', '0',
        *options, str(path)], input=raw.tobytes(), timeout=10, check=True, purpose='clock fixture')


@pytest.mark.parametrize('rate', [Fraction(24000,1001), Fraction(30000,1001),
                                  Fraction(60000,1001), Fraction(60)])
def test_actual_frames(tmp_path, rate):
    source = tmp_path/'original.mp4'
    make(source, rate)
    intervals = [(source, 147, 2369), (source, 2432, 2434), (source, 2498, 2560),
                 (source, 2582, 2887), (source, 3209, 5866)]
    expected = []
    cursor = 0
    for _, a, b in intervals:
        end = cursor+b-a
        ahead = Fraction(54, 100)   # half a millisecond, and the guard of cut_frames
        expected.extend(floor((stored(a, rate)-stored(cursor, rate)+ahead)*rate/1000+i)
                        for i in range(max(0, ceil((cursor-Fraction(1, 2))*rate/1000)), ceil((end-Fraction(1, 2))*rate/1000)))
        cursor = end
    target = tmp_path/'smart.mp4'
    auto = job_for(source, target, intervals, 'auto')
    auto.video_graph.update(fps=round(float(rate), 3), audio_mix=[])
    auto.settings.audio_codec = 'none'
    run_render_job(shutil.which('ffmpeg'), auto)
    stats = auto.completion_metadata['packet_export']
    assert stats['copied_packets'] and stats['encoded_frames']
    assert frame_ids(target) == expected
    job = job_for(source, tmp_path/'full.mp4', intervals, 'full')
    job.video_graph.update(fps=round(float(rate), 3), audio_mix=[])
    job.settings.audio_codec = 'none'
    result = run_render_job(shutil.which('ffmpeg'), job)
    assert frame_ids(result) == expected


def test_long_fractional_timeline():
    rate = Fraction(60000, 1001)
    intervals = [('file', .003, 3600.017)] * 12 + [('file', .501, .502)] * 997
    result = quantize(intervals, rate)
    assert sum(round((b-a)*rate) for _,a,b in result) == ceil((12*3600014+997)*rate/1000)


@pytest.mark.parametrize('options', [('-output_ts_offset', '90'),
    ('-vf', "select=not(eq(mod(n\\,3)\\,1)),setsar=1,format=yuv420p", '-fps_mode', 'vfr')])
def test_irregular_source_not_aligned(tmp_path, options):
    source = tmp_path/'irregular.mp4'
    make(source, 30, options=options)
    assert aligned_stamp(source, Fraction(123,1000), Fraction(30)) is None
