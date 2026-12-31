"""2026-12-06: the exported video began with a black frame.

The preview showed a picture at 00:00, the export's frame 0 was black. The
direct filtergraph places each base clip at ``ceil((in - start) * fps)``; a
first clip starting 1-15 ms after zero (grid rounding, a razor split) got a
one-frame ``color=black`` piece in front of it. Real FFmpeg pixels below.
"""
from fractions import Fraction
from pathlib import Path

import pytest

from twobyteasr.exports.cut_frames import snap_subframe_gap
from twobyteasr.exports.export_filtergraph import compile_video_filtergraph
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.system.processes import run_hidden_subprocess


FFMPEG = Path(__file__).resolve().parents[1] / 'tools/ffmpeg/bin/ffmpeg.exe'
needs_ffmpeg = pytest.mark.skipif(not FFMPEG.is_file(), reason='bundled ffmpeg required')


def run(command):
    return run_hidden_subprocess(command, purpose='export first frame regression',
                                 capture_output=True, check=True, timeout=20)


@pytest.fixture
def sources(tmp_path):
    red = tmp_path / 'red.mkv'
    blue = tmp_path / 'blue.mkv'
    run([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i',
         'color=red:s=16x16:r=10:d=1', '-c:v', 'ffv1', str(red)])
    run([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i',
         'color=blue:s=16x16:r=10:d=1', '-c:v', 'ffv1', str(blue)])
    return red, blue


def clip(id, asset, start, end, *, source_start=0):
    return dict(id=id, asset_id=asset, timeline_in_ms=start, timeline_out_ms=end,
                source_in_ms=source_start, source_out_ms=source_start + (end - start),
                playback_rate=1)


def export(tmp_path, sources, clips, *, duration=0.6):
    graph = dict(width=16, height=16, fps=10, duration_ms=1000, audio_mix={},
                 media_pool=[dict(asset_id=str(i), canonical_source=str(path),
                                  video_metadata={'has_video': True})
                             for i, path in enumerate(sources)],
                 video_tracks=[dict(enabled=True, clips=clips)])
    output = tmp_path / 'result.mkv'
    job = RenderJob(str(sources[0]), '', str(output),
                    RenderSettings(width=16, height=16, fps=10, audio_codec='none'),
                    start_seconds=0, duration_seconds=duration, direct_video_graph=graph)
    args = compile_video_filtergraph(FFMPEG, job, 'null')
    run([str(FFMPEG), '-v', 'error', '-y', *args, '-c:v', 'ffv1', str(output)])
    raw = run([str(FFMPEG), '-v', 'error', '-i', str(output), '-f', 'rawvideo',
               '-pix_fmt', 'rgb24', '-']).stdout
    return args, [tuple(raw[i:i + 3]) for i in range(0, len(raw), 16 * 16 * 3)]


def color(pixel):
    named = {'red': (255, 0, 0), 'blue': (0, 0, 255), 'black': (0, 0, 0)}
    for name, value in named.items():
        if all(abs(a - b) < 12 for a, b in zip(pixel, value)):
            return name
    return str(pixel)


def test_snap_only_absorbs_a_single_subframe_gap():
    fps = Fraction(10)
    start = Fraction(0)
    assert snap_subframe_gap(1, 0, 1, start, fps) == 0      # 1 ms after zero
    assert snap_subframe_gap(1, 0, 99, start, fps) == 0     # 99 ms < one 100 ms frame
    assert snap_subframe_gap(1, 0, 100, start, fps) == 1    # a whole frame is a real gap
    assert snap_subframe_gap(2, 0, 150, start, fps) == 2    # gaps of 1+ frame stay
    assert snap_subframe_gap(4, 3, 310, start, fps) == 3    # mid-timeline sub-frame seam
    assert snap_subframe_gap(3, 3, 300, start, fps) == 3    # on the grid: unchanged


@needs_ffmpeg
@pytest.mark.parametrize('offset_ms', [1, 15, 60])
def test_frame_zero_is_the_first_clip_not_black(sources, tmp_path, offset_ms):
    args, frames = export(tmp_path, sources, [clip('a', '0', offset_ms, 600)])
    assert len(frames) == 6
    assert color(frames[0]) == 'red', frames[0]
    assert all(color(frame) == 'red' for frame in frames)
    assert 'color=c=black' not in ' '.join(args)


@needs_ffmpeg
def test_subframe_seam_between_clips_has_no_black_flash(sources, tmp_path):
    # A ends on frame 3 (300 ms); B starts 30 ms later — less than a frame.
    _args, frames = export(tmp_path, sources, [clip('a', '0', 0, 300), clip('b', '1', 330, 600)])
    assert [color(frame) for frame in frames] == ['red'] * 3 + ['blue'] * 3


@needs_ffmpeg
def test_a_real_gap_of_one_frame_or_more_stays_black(sources, tmp_path):
    _args, frames = export(tmp_path, sources, [clip('a', '0', 0, 200), clip('b', '1', 400, 600)])
    assert [color(frame) for frame in frames] == ['red', 'red', 'black', 'black', 'blue', 'blue']
