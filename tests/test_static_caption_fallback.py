"""CPU partition clocks, resource guardrails and failure isolation."""
from fractions import Fraction
from types import SimpleNamespace

import pytest

from twobyteasr.exports import static_caption_fallback as cpu
from twobyteasr.exports import export_filtergraph, native_frame_windows, parallel_video_export
from twobyteasr.exports.static_caption_timeline import caption_section
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


def test_threads_are_split_between_graph_inputs_and_workers(monkeypatch):
    monkeypatch.setattr(cpu, 'physical_cores', lambda: 16)
    assert cpu.thread_budget() == (8, 8)
    assert cpu.thread_budget(4) == (2, 2)
    assert cpu.thread_budget(4, 8) == (2, 1)


def test_clip_manifest_retains_held_picture_and_transparent_gaps(tmp_path):
    sparse = dict(path=tmp_path/'captions.ffconcat', entries=[
        (0, 60, 'first.png'), (60, 90, 'blank.png'), (90, 120, 'last.png')])
    clipped = caption_section(sparse, 30, 66, Fraction(60))
    lines = clipped['path'].read_text('utf8').splitlines()
    assert [line for line in lines if line.startswith('file')] == [
        "file 'first.png'", "file 'blank.png'", "file 'last.png'", "file 'last.png'"]
    assert [float(line.split()[1]) for line in lines if line.startswith('duration')] == [.5, .5, .1]
    with pytest.raises(ValueError):
        caption_section(sparse, 80, 41, Fraction(60))


@pytest.fixture
def job(tmp_path, monkeypatch):
    source = tmp_path/'movie.mp4'
    source.touch()
    monkeypatch.setattr(native_frame_windows, '_stream_shape', lambda *a, **k:
                        (1920, 1080, Fraction(62336, 60), 1, Fraction(60), True))
    clip = dict(asset_id='v', id='c', source_in_ms=35033, source_out_ms=1038933,
                timeline_in_ms=0, timeline_out_ms=1003900, playback_rate=1)
    graph = dict(video_tracks=[dict(clips=[clip])], audio_mix=[],
                 media_pool=[dict(asset_id='v', canonical_source=str(source))])
    return RenderJob(str(source), '', str(tmp_path/'out.mp4'), RenderSettings(
        width=1920, height=1080, fps=60, encoder='h264_nvenc', audio_codec='none'),
        duration_seconds=1003.9, direct_video_graph=graph)


def test_cfr_edges_and_resource_limits(job, monkeypatch):
    from twobyteasr.exports import export_acceleration
    import psutil
    gib = 1024**3
    device = dict(free_vram_bytes=10*gib, encoder_percent=0, decoder_percent=0, gpu_percent=0)
    monkeypatch.setattr(export_acceleration, 'device_observation', lambda: device)
    monkeypatch.setattr(cpu, 'physical_cores', lambda: 16)
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=16*gib))
    monkeypatch.setattr(cpu.shutil, 'disk_usage', lambda p: SimpleNamespace(free=100*gib))
    assert cpu.cfr_source(job.media_path, Fraction(35033,1000), Fraction(60))[0] == Fraction(2102,60)
    assert cpu.cfr_source(job.media_path, Fraction(35037,1000), Fraction(60)) is None
    for lanes in range(5):
        job.export_context['parallel_segments'] = lanes
        assert cpu.parallel_workers(job) == (lanes or 4)
    clips = job.direct_video_graph['video_tracks'][0]['clips']
    clips.append(dict(clips[0], id='next', timeline_in_ms=500033, source_in_ms=535066))
    clips[0].update(timeline_out_ms=500033, source_out_ms=535066)
    assert cpu.parallel_workers(job) == 4
    device.update(encoder_percent=98)
    assert cpu.parallel_workers(job) == 1
    device.update(encoder_percent=0)
    monkeypatch.setattr(native_frame_windows, '_stream_shape', lambda *a, **k: None)
    assert cpu.parallel_workers(job) == 1


def test_mixed_part_uses_global_ass_and_local_png_clock(job, monkeypatch, tmp_path):
    from twobyteasr.exports import timeline_media, video_seek_window
    monkeypatch.setattr(timeline_media, 'resolve_video_graph', lambda g, binary: g)
    monkeypatch.setattr(video_seek_window, 'video_seek_window', lambda *args, reader=None: 35)
    sparse = dict(path=tmp_path/'captions.ffconcat', sparse=True, bounds=(10,10,110,110),
                  entries=[(0,60234,'held.png')])
    job.export_context.update(static_cpu=dict(sparse=sparse, native_filter='ass=filename=segment.ass'),
                              _static_first=60, _native_start='1', _native_count=90, _workers=4)
    job.duration_seconds = 1.5
    job.preview_url = 'preview'
    args = export_filtergraph.compile_video_filtergraph('ffmpeg', job, 'null')
    graph = args[args.index('-filter_complex')+1]
    assert 'trim=start=1.025000000,settb=1/(60),setpts=N' in graph
    assert 'settb=1/(60),setpts=N[staticclock]' in graph
    # Project time includes the half-ms cue-edge allowance and one libass tick.
    assert 'settb=1/1002000,setpts=N*16700+1002502,ass=filename=segment.ass,setpts=PTS-STARTPTS' in graph
    assert Fraction(1002502-1, 1002000) == Fraction(1) + Fraction(1, 2000)
    assert Fraction(16700, 1002000) == Fraction(1, 60)
    assert str(tmp_path/'captions-60.ffconcat') in args
    assert 'fps=2:' in graph and 'min(960,iw)' in graph
    assert args.count('-filter_complex_threads') == 1


def test_serial_retry_never_restarts_cancelled_job(job, monkeypatch):
    monkeypatch.setattr(cpu, 'parallel_workers', lambda _: 3)
    def fail(binary, ready, **kwargs):
        assert ready.export_context['parallel_decision']['segments'] == 3
        raise RuntimeError('session')
    monkeypatch.setattr(parallel_video_export, 'render_parallel_native', fail)
    assert cpu.attempt(job, 'ffmpeg', {}, None, None, None, None) is None
    assert 'static_cpu' not in job.export_context
    assert job.completion_metadata['parallel_segments'] == 1
    with pytest.raises(InterruptedError):
        cpu.attempt(job, 'ffmpeg', {}, None, None, lambda: True, None)

    def changed(*args, **kwargs):
        raise parallel_video_export.SourceChanged('changed')
    monkeypatch.setattr(parallel_video_export, 'render_parallel_native', changed)
    with pytest.raises(parallel_video_export.SourceChanged):
        cpu.attempt(job, 'ffmpeg', {}, None, None, None, None)
