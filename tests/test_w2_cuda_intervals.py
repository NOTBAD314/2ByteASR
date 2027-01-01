"""Compare uncompressed source planes across CUDA / ordinary graph boundaries."""
from dataclasses import replace
from fractions import Fraction
from itertools import chain
from types import SimpleNamespace

import pytest

from twobyteasr.exports import transition_cuda as cuda
from twobyteasr.exports.export_filtergraph import compile_video_filtergraph
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


RATES = [Fraction(n, 1001) for n in (24000, 30000, 60000)] + [Fraction(30), Fraction(60)]
COLORS = {'bt709': ['-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709',
                    '-color_trc', 'bt709'],
          'bt601': ['-color_range', 'tv', '-colorspace', 'smpte170m', '-color_primaries', 'smpte170m',
                    '-color_trc', 'smpte170m'],
          'untagged': []}


@pytest.fixture(scope='module')
def ffmpeg():
    tool = ffmpeg_tool()
    if not tool.is_file():
        pytest.skip('needs FFmpeg')
    return tool


@pytest.fixture(scope='module')
def card(ffmpeg):
    run = run_hidden_subprocess([str(ffmpeg), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                                 'color=s=320x180:d=0.1', '-c:v', 'h264_nvenc', '-f', 'null', '-'],
                                purpose='W2 device check', capture_output=True, timeout=12)
    if run.returncode:
        pytest.skip('requires NVDEC and NVENC')


def mixed_speed(folder, ffmpeg, rate, color, *, size=(320, 180), audio=False, frames=12):
    w, h = size
    folder.mkdir(exist_ok=True)
    path = folder / f'pattern-{rate.numerator}-{color}.mp4'
    if not path.exists():
        sound = ['-f', 'lavfi', '-i', 'sine=sample_rate=48000:duration=4', '-c:a', 'aac', '-ac', '2'] if audio else []
        matrix = 'bt709' if color == 'bt709' else 'smpte170m'
        tags = ['-vf', f'setparams=range=tv:colorspace={matrix}:color_primaries={matrix}:color_trc={matrix}'] if COLORS[color] else []
        run_hidden_subprocess([str(ffmpeg), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
            f'testsrc2=size={w}x{h}:rate={rate}:duration=4', *sound, '-c:v', 'libx264', '-threads', '2',
            '-frames:v', str(4*frames), '-g', '12', '-pix_fmt', 'yuv420p', *tags, *COLORS[color], str(path)],
            purpose='mixed clock input', check=True, capture_output=True, timeout=35)

    def stamp(frame):
        return round(1000*frame/rate)
    length = stamp(frames*3)
    project = SubtitleProject(StudioMedia(str(path), duration_ms=stamp(frames*4), width=w, height=h))
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, fps=float(rate))
    project.media_pool[0].audio_metadata.update(has_audio=audio)
    graph = capture_video_graph(project)
    track = graph['video_tracks'][0]
    clip = track['clips'][0]
    track['clips'] = [dict(clip, id=f'c{i}', timeline_in_ms=stamp(frames*i),
        timeline_out_ms=stamp(frames*(i+1)), source_in_ms=stamp(frames*a), source_out_ms=stamp(frames*b),
        playback_rate=b-a) for i,(a,b) in enumerate([(0,1),(1,3),(3,4)])]
    if audio:
        for layer in graph['audio_mix']:
            layer.update(source_out_ms=length, timeline_out_ms=length)
    else:
        graph['audio_mix'] = []
    graph['duration_ms'] = length
    settings = RenderSettings(encoder='h264_nvenc', preset='p4', quality_mode='cq', quality=17, fps=float(rate),
                              width=w, height=h, audio_codec='aac' if audio else 'none')
    return RenderJob(str(path), '', str(folder/'mixed.mp4'), settings, duration_seconds=length/1000,
                     direct_video_graph=graph, export_context={'delivery_mode':'full', 'parallel_segments':2})


def section(job, spec, first, last):
    rate = spec['rate']
    part = replace(job, start_seconds=float(first/rate), duration_seconds=float((last-first)/rate),
                   settings=replace(job.settings, audio_codec='none'),
                   export_context=dict(job.export_context, transition_cuda=spec, _static_first=first,
                                       _native_count=last-first, _native_start=str(first/rate),
                                       _parallel_timeline=('0', first, spec['count']), _sample_clocks=spec['clocks']))
    return cuda.interval_job(part, first, last)


def raw(ffmpeg, job):
    if job.export_context.get('transition_cuda'):
        args = cuda.arguments(job)
        at = args.index('-filter_complex') + 1
        args[at] = args[at].replace('[out]', ',hwdownload,format=nv12,format=yuv420p[out]')
    else:
        args = compile_video_filtergraph(ffmpeg, job, 'null')
    proc = run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-nostdin', *args, '-fps_mode', 'passthrough',
                                  '-pix_fmt', 'yuv420p', '-f', 'framemd5', '-'], capture_output=True,
                                 purpose='W2 compare uncompressed picture planes', timeout=25)
    assert proc.returncode == 0, proc.stderr.decode('utf8', 'replace')[-800:]
    return [line.rsplit(b',', 1)[-1].strip() for line in proc.stdout.splitlines() if not line.startswith(b'#')]


@pytest.mark.parametrize('rate', RATES)
@pytest.mark.parametrize('color', COLORS)
def test_only_retimed_window_uses_ordinary_graph_and_every_plane_matches(tmp_path, ffmpeg, card, rate, color):
    job = mixed_speed(tmp_path, ffmpeg, rate, color)
    spec = cuda.plan(job)
    assert spec['ordinary'] == [(12,24)] and spec['count'] == 36
    assert spec['signature'] == {'bt709':(1,1,1,1), 'bt601':(1,6,6,6), 'untagged':(0,2,2,2)}[color]
    parts = cuda.partitions(spec, 1)
    assert parts == [(0,12),(12,24),(24,36)]
    jobs = [section(job, spec, a, b) for a,b in parts]
    assert ['transition_cuda' in p.export_context for p in jobs] == [True, False, True]
    expected = raw(ffmpeg, job)
    actual = list(chain.from_iterable(raw(ffmpeg, p) for p in jobs))
    assert len(expected) == len(actual) == 36
    assert expected == actual, [i for i,(a,b) in enumerate(zip(expected, actual)) if a != b]


def test_seam_has_one_owner_and_no_partial_interval_can_start():
    assert cuda._ordinary_intervals([(7,16,'speed'),(16,21,'speed')], (4,10)) == [(4,21)]
    job = SimpleNamespace(export_context=dict(transition_cuda=dict(ordinary=[(4,21)])))
    with pytest.raises(cuda.Unsupported):
        cuda.interval_job(job, 0, 20)


@pytest.mark.parametrize('fps', [Fraction(24000,1001),Fraction(30000,1001),Fraction(60000,1001)])
def test_decimal_and_fractional_clocks_do_not_silently_diverge(fps):
    from twobyteasr.exports.static_caption_clock import Presentation
    grid = Presentation(fps.numerator, [i*1001 for i in range(51)], Fraction(0), Fraction(0))
    cut = cuda.Cut(0, 49, '', 0, grid)
    assert cuda._same_samples(cut, Fraction(0), Fraction(0), Fraction(str(round(float(fps), 3))))
    assert not cuda._same_samples(cut, Fraction(0), Fraction(0), fps+1)


def test_legacy_bridge_only_for_a_failed_device_transfer():
    from twobyteasr.exports.gpu_window_command import transfer_failure
    error = RuntimeError('cuImportExternalMemory failed')
    assert transfer_failure(dict(shader_gpu=True), error)
    assert not transfer_failure(dict(shader_gpu=True, host_bridge=True), error)
    assert not transfer_failure(dict(shader_gpu=True), RuntimeError('disk full'))
    assert not transfer_failure({}, error)


def test_transfer_error_with_cuda_diagnostic_is_not_a_device_loss():
    from twobyteasr.exports.gpu_window_command import transfer_failure
    from twobyteasr.exports.export_failure import ffmpeg_failure
    spec = dict(shader_gpu=True)
    for text, retry in [('Failed to transfer data to output frame: CUDA_ERROR_NOT_SUPPORTED', True),
                        ('Failed to map frame: device lost', False),
                        ('Failed to transfer data to output frame: No space left on device', False),
                        ('Failed to import Vulkan: out of memory', False)]:
        assert transfer_failure(spec, ffmpeg_failure(1, text, encoder='h264_nvenc')) is retry


def test_same_size_replacement_refreshes_the_presentation_table(tmp_path, ffmpeg):
    import os
    from twobyteasr.exports import native_frame_windows
    job = mixed_speed(tmp_path, ffmpeg, Fraction(30), 'bt709')
    source = job.media_path
    table = native_frame_windows._stream_shape
    old = cuda.plan(job)
    misses = table.cache_info().misses
    stat = os.stat(source)
    other = tmp_path/'new.mp4'
    with open(source, 'rb') as before:
        other.write_bytes(before.read())
    other.replace(source)
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    new = cuda.plan(job)
    assert old['versions'] != new['versions']
    assert table.cache_info().misses > misses


def test_jitter_is_not_a_cfr_proof(tmp_path, ffmpeg, monkeypatch):
    from twobyteasr.exports import native_frame_windows
    from twobyteasr.exports.static_caption_clock import Presentation
    import numpy as np
    ticks = np.arange(48) * 1000
    ticks[1] = 1100
    job = mixed_speed(tmp_path, ffmpeg, Fraction(30), 'bt709')
    grid = Presentation(30000, ticks, Fraction(0), Fraction(0))
    monkeypatch.setattr(native_frame_windows, '_stream_shape',
        lambda *a, **k: (320, 180, 1.6, 1, Fraction(30), True, (1,1,1,1), grid))
    spec = cuda.plan(job)
    assert spec['ordinary'] == [(0, 24)] and list(spec['clocks']) == ['c2']


def test_untagged_sd_and_hd_cannot_share_an_inferred_matrix(tmp_path, ffmpeg):
    job = mixed_speed(tmp_path, ffmpeg, Fraction(30), 'untagged')
    second = mixed_speed(tmp_path/'hd', ffmpeg, Fraction(30), 'untagged', size=(1280,720))
    graph = job.direct_video_graph
    asset = second.direct_video_graph['media_pool'][0]
    graph['media_pool'].append(asset)
    graph['video_tracks'][0]['clips'][2]['asset_id'] = asset['asset_id']
    with pytest.raises(cuda.Unsupported, match='colour'):
        cuda.plan(job)


@pytest.mark.parametrize('error', ['No space left on device', '', 'Could not find tag for codec'])
def test_terminal_failures_do_not_relaunch_standard_path(tmp_path, ffmpeg, monkeypatch, error):
    from twobyteasr.exports import parallel_video_export
    from twobyteasr.exports.export_failure import ffmpeg_failure, ExportFailure
    monkeypatch.setenv('TWOBYTEASR_TRANSITION_CUDA', '1')
    job = mixed_speed(tmp_path, ffmpeg, Fraction(30), 'bt709')
    monkeypatch.setattr(cuda, 'lanes_that_fit', lambda *a: 1)
    monkeypatch.setattr('twobyteasr.exports.gpu_caption_layers._tools_present', lambda *a: True)
    monkeypatch.setattr('twobyteasr.exports.lane_budget.settled', lambda *a: {})
    def reject(*args, **kwargs):
        raise ffmpeg_failure(1, error, encoder='h264_nvenc')
    monkeypatch.setattr(parallel_video_export, 'render_parallel_native', reject)
    with pytest.raises(ExportFailure):
        cuda.attempt(ffmpeg, job)


@pytest.mark.parametrize('rate', sorted(cuda.RATES))
def test_movie_timescale_contains_audio_and_picture_lattices(rate):
    from twobyteasr.exports.parallel_video_export import _movie_clock
    scale = _movie_clock(rate)
    assert scale % 48000 == 0 and (scale / rate).denominator == 1
