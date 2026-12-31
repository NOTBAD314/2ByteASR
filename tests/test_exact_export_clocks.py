"""Frame identities and stream-copy guards. No external media needed."""

from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import pytest

from twobyteasr.exports.parallel_video_export import frame_partitions
from twobyteasr.exports.smart_gop import GopUnavailable, Run, runs
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


def test_gop_plan_never_copies_partial_idr_gop():
    assert runs([0, 60, 120, 180, 195], 15, 189) == [Run(0, 45), Run(45, 165, 60), Run(165, 174)]
    assert runs([0, 60, 120], 60, 120) == [Run(0, 60, 60)]
    with pytest.raises(GopUnavailable):
        runs([0, 60, 120], 5, 66)
    with pytest.raises(GopUnavailable):
        runs([0, 60], 5, 61)


def test_device_windows_do_not_cut_through_raster():
    from twobyteasr.exports.transition_cuda import Cut, partitions

    cuts = [Cut(i * 60, (i + 1) * 60, 'clip', 0, None) for i in range(30)]
    spec = dict(count=1800, rate=Fraction(60), span=(595, 625), cuts=cuts)
    parts = partitions(spec, 3)
    assert parts[0][0] == 0 and parts[-1][-1] == 1800
    assert all(a == b for (_, a), (b, _) in zip(parts, parts[1:]))
    assert all(not (595 < a < 625 or 595 < b < 625) for a, b in parts)


def test_interior_partition_preserves_reference_pixels_with_b_frames_and_49ms_video(tmp_path):
    from twobyteasr.exports.export_filtergraph import compile_video_filtergraph
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.system.processes import run_hidden_subprocess

    f = ffmpeg_tool()
    path = tmp_path / 'phase.mp4'
    run_hidden_subprocess(
        [
            str(f),
            '-v',
            'error',
            '-itsoffset',
            '0.049',
            '-f',
            'lavfi',
            '-i',
            'testsrc2=s=160x90:r=60:d=5',
            '-f',
            'lavfi',
            '-i',
            'sine=sample_rate=48000:duration=5',
            '-map',
            '0:v',
            '-map',
            '1:a',
            '-c:a',
            'aac',
            '-fps_mode',
            'passthrough',
            '-enc_time_base',
            '1/16000',
            '-video_track_timescale',
            '16000',
            '-c:v',
            'libx264',
            '-preset',
            'ultrafast',
            '-threads',
            '1',
            '-bf',
            '2',
            '-g',
            '80',
            str(path),
        ],
        purpose='generate 49ms video-lead fixture with reordered frames',
        capture_output=True,
        check=True,
        timeout=12,
    )
    project = SubtitleProject(StudioMedia(str(path), duration_ms=5000, width=160, height=90))
    project.validate()
    origin = Fraction(137, 1000)
    job = RenderJob(
        str(path),
        '',
        str(tmp_path / 'never-published.mp4'),
        RenderSettings(encoder='libx264', width=160, height=90, fps=60, audio_codec='none'),
        start_seconds=origin,
        duration_seconds=4,
        direct_video_graph=capture_video_graph(project),
    )

    def sha(item):
        args = compile_video_filtergraph(f, item, 'null')
        output = run_hidden_subprocess(
            [str(f), '-v', 'error', *args, '-f', 'framemd5', '-'],
            purpose='read exact input identities under different NVENC work partitions without GPU',
            capture_output=True,
            check=True,
            timeout=12,
        )
        return [line.rsplit(b',', 1)[-1] for line in output.stdout.splitlines() if not line.startswith(b'#')]

    ref = sha(job)
    assert len(ref) == 240 and len(set(ref)) > 100
    for workers in (2, 3, 4):
        actual = []
        for first, last in frame_partitions(job.duration_seconds, 60, workers):
            ready = replace(
                job,
                start_seconds=origin + Fraction(first, 60),
                duration_seconds=Fraction(last - first, 60),
                export_context={
                    '_native_start': str(origin + Fraction(first, 60)),
                    '_native_count': last - first,
                    '_parallel_timeline': (str(origin), first, 240),
                },
            )
            actual += sha(ready)
        assert actual == ref

    # If a device worker fails, the retry takes the very same sequence of
    # MP4 samples on the CPU. Compare every plane to a decoder-only trim.
    from twobyteasr.exports.native_frame_windows import _stream_shape
    from twobyteasr.exports.cut_frames import GUARD
    from twobyteasr.exports.transition_cuda import Cut

    stat = path.stat()
    grid = _stream_shape(str(path), stat.st_size, stat.st_mtime_ns, recording=True)[7]
    clip = job.direct_video_graph['video_tracks'][0]['clips'][0]
    cut = Cut(0, 240, str(path), grid.on_screen(origin, GUARD, Fraction(60), 240), grid)
    packet_hashes = run_hidden_subprocess(
        [str(f), '-v', 'error', '-i', str(path), '-map', '0:v',
         '-vf', f'trim=start_frame={cut.source}:end_frame={cut.source + 240},settb=1/60,setpts=N',
         '-f', 'framemd5', '-'],
        purpose='reference for exact recording clock fallback', capture_output=True, check=True, timeout=12)
    expected = [line.rsplit(b',', 1)[-1] for line in packet_hashes.stdout.splitlines() if not line.startswith(b'#')]
    assert len(expected) == 240
    for first, last in frame_partitions(4, 60, 3):
        item = replace(job, start_seconds=origin + Fraction(first, 60), duration_seconds=Fraction(last-first, 60),
                       export_context={'_sample_clocks': {clip['id']: cut}, '_static_first': first,
                                       '_native_count': last-first})
        assert sha(item) == expected[first:last]


def test_recording_razor_and_seam_follow_one_continuous_display_index():
    from twobyteasr.exports.cut_frames import GUARD
    from twobyteasr.exports.static_caption_clock import Presentation
    from twobyteasr.exports.transition_cuda import Unsupported, anchor

    grid = Presentation(16000, [0, 272, 528, 800, 1072, 1344], Fraction(49, 1000), 0)
    start, rate = grid.first + Fraction(39, 40*60), Fraction(60)
    first = anchor(None, 0, 3, 'a', start, GUARD, grid, rate)
    # Judged anew, the second slice would open on the picture before: its stamps lie later than those of the first.
    second = anchor(first, 3, 5, 'a', start + 3/rate, GUARD, grid, rate)
    assert grid.on_screen(start + 3/rate, GUARD, rate, 2) == 3
    assert (first.source, second.source) == (1, 4)
    assert first.stamp(2) == second.stamp(2) == grid.stamp(3)
    assert first.stamp(3) == second.stamp(3) == grid.stamp(4)
    assert [second.stamp(i) for i in range(3, 5)] == [grid.stamp(4), grid.stamp(5)]
    with pytest.raises(Unsupported):
        first.stamp(-2)
    with pytest.raises(Unsupported):
        second.stamp(6)


def test_cuda_trim_is_absolute_exclusive_and_has_no_frame_download():
    from twobyteasr.exports.static_caption_clock import Presentation
    from twobyteasr.exports.transition_cuda import Cut, arguments

    ticks = [round(i * 16000 / 60) for i in range(2000)]
    grid = Presentation(16000, ticks, Fraction(49, 1000), 0)
    spec = dict(
        width=1920, height=1080, rate=Fraction(60), span=(283, 313), cuts=[Cut(0, 1200, 'one.mp4', 100, grid)]
    )
    job = SimpleNamespace(
        export_context=dict(transition_cuda=spec, _static_first=600, _native_count=600), preview_url=''
    )
    args = arguments(job)
    graph = args[args.index('-filter_complex') + 1]
    assert 'hwdownload' not in graph and 'fps=' not in graph and 'pipe:0' not in args
    assert f'trim=start_pts={784 + ticks[700]}:end_pts={784 + ticks[1300]}' in graph
    job.export_context['_static_first'] = 0
    job.preview_url = 'local'
    args = arguments(job)
    graph = args[args.index('-filter_complex') + 1]
    assert args.count('pipe:0') == 1
    assert f'end_pts={784 + ticks[383]}' in graph and f'start_pts={784 + ticks[413]}' in graph
    assert graph.count('hwdownload') == 1
    assert 'scale_cuda=format=nv12:passthrough=0,hwdownload' in graph


@pytest.mark.parametrize('shape', [(191, 107), (1920, 1080)])
def test_glitch_bands_match_original_sampling(shape):
    import math
    import numpy as np
    from PIL import Image
    from twobyteasr.playback.video_effects_engine import _signal, _axes, _sample, _joined

    w, h = shape
    pixels = np.random.default_rng(5).integers(0, 256, (h, w, 3), np.uint8)
    x, y = _axes(shape)
    phase = 0.47
    amount = 0.72 * math.sin(phase * math.pi)
    actual = _signal('jlitch', Image.fromarray(pixels), dict(amount=amount, seed=17), phase, None)
    rng = np.random.default_rng(17 + int(phase * 36))
    band = max(2, h // 23)
    rows = math.ceil(h / band)
    shift = ((rng.random(rows) - 0.5) * (rng.random(rows) > 0.38)).repeat(band)[:h, None] * amount
    old = _joined(
        _sample(pixels, x + shift * 0.55 + 0.012 * amount, y, True),
        _sample(pixels, x + shift * 0.4, y, True),
        _sample(pixels, x - shift * 0.16, y, True),
    )
    np.testing.assert_array_equal(np.asarray(actual), old)
