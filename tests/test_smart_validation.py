"""Strict verification includes the actual frames on both sides of all joins."""
import pytest
from tests.test_export_fast_validation import media
from twobyteasr.exports.export_validation import validate_output


def test_all_boundaries(media):
    ffmpeg, output = media
    cuts = [i/30 for i in range(13, 230, 13)]
    data = validate_output(ffmpeg, output, duration=8, fps=30, mode='smart',
                           expected_audio=True, cut_points=cuts)
    assert all(float(s['start_time']) == 0 for s in data['streams'])
    validation = data['validation']
    assert validation['sample_method'] == 'all_join_frames'
    assert not validation['full_decode']
    frames = set()
    for row in validation['windows']:
        first = round(row['first_video_seconds']*30)
        frames.update(range(first, first+row['decoded_video_frames']))
    assert {0,239} <= frames
    assert all({i-1, i} <= frames for i in range(13,230,13))
    assert len(frames) < 200
    with pytest.raises(InterruptedError):
        validate_output(ffmpeg, output, mode='smart', cancelled=lambda: True)


def test_real_fractional_cut(tmp_path):
    from fractions import Fraction
    from tests.test_precise_clock import make
    from twobyteasr.exports.precise_clock import quantize
    from twobyteasr.exports.precise_gop import render_video
    from twobyteasr.system.platform_media import ffmpeg_tool
    source, output = tmp_path/'original.mp4', tmp_path/'video.mp4'
    rate = Fraction(60000, 1001)
    make(source, rate)
    parts = quantize([(source, .123, 2.592), (source, 2.999, 5.37)], rate)
    stats = render_video(parts, output, None, None)
    data = validate_output(ffmpeg_tool(), output, fps=float(rate), mode='smart',
                           cut_points=[2.469, 1., 3.5], expected_audio=False)
    frames = stats['encoded_frames'] + stats['copied_packets']
    last = data['validation']['windows'][-1]
    assert round(last['first_video_seconds']*rate)+last['decoded_video_frames'] == frames
