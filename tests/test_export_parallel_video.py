"""Actual NVENC segments: caption seams, exact audio, failure and cancellation."""
from dataclasses import replace
from pathlib import Path
import threading

import av
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.exports.parallel_video_export import frame_partitions
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.export_timeline import write_export_ass
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.projects.studio_project import SubtitleProject, StudioCue, StudioMedia
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


@pytest.fixture
def fixture(tmp_path):
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'source.mp4'
    ffmpeg = ffmpeg_tool()
    run_hidden_subprocess([str(ffmpeg), '-v','error','-f','lavfi','-i',
        "color=c=0x204080:s=320x180:r=30:d=6", '-f','lavfi','-i',
        r"aevalsrc=if(between(mod(t\,1)\,0.4\,0.52)\,0.5*sin(2*PI*800*t)\,0):s=48000:d=6",
        '-c:v','libx264','-preset','ultrafast','-threads','2','-c:a','aac',str(source)],
        purpose='parallel export fixture', capture_output=True, check=True, timeout=20)
    project = SubtitleProject(media=StudioMedia(str(source), duration_ms=6000, width=320, height=180),
        cues=[StudioCue('a', 1000, 1400, 'ORIGINAL'), StudioCue('cross', 2800, 3200, 'CROSS SEAM')])
    project.validate()
    project.styles[0].primary_color = '#FF0000'
    project.styles[0].font_size = 120
    project.styles[0].bold = True
    yield app, ffmpeg, project


def audio(path):
    with av.open(str(path)) as container:
        return np.concatenate([f.to_ndarray() for f in container.decode(audio=0)], axis=1)


@pytest.mark.parametrize('fps,start,duration', [(30, 0, 6), (60000/1001, .137, 4.573)])
def test_parallel_seams_keep_captions_and_continuous_audio(tmp_path, fixture, fps, start, duration):
    app, ffmpeg, project = fixture
    ass = tmp_path/'captions.ass'
    write_export_ass(project, ass, fps=fps)
    common = RenderJob(project.media.path, str(ass), '',
        RenderSettings(encoder='h264_nvenc', preset='p4', quality_mode='cq', quality=12,
            width=320, height=180, fps=fps, audio_codec='aac'),
        start_seconds=start, duration_seconds=duration, video_graph=capture_video_graph(project))
    jobs = [replace(common, output_path=str(tmp_path/f'{count}.mp4'), completion_metadata={},
                    export_context={'parallel_segments':count}) for count in (1,2)]
    for job in jobs:run_render_job(ffmpeg, job)
    before, after = audio(jobs[0].output_path), audio(jobs[1].output_path)
    assert np.array_equal(before, after), 'Audio must be encoded once across the video segment seam'
    with av.open(jobs[1].output_path) as media:
        frames = 0
        for frame in media.decode(video=0):
            frames += 1
            at = start+float(frame.pts*frame.time_base)
            rgb = frame.to_ndarray(format='rgb24')
            visible = np.count_nonzero((rgb[:,:,0]>150)&(rgb[:,:,1]<100)&(rgb[:,:,2]<100))>10
            expected = any(c.start_ms/1000 <= at < c.end_ms/1000 for c in project.cues)
            if visible != expected:
                assert min(abs(at-v/1000) for c in project.cues for v in (c.start_ms,c.end_ms)) <= 1/fps+.002
        assert abs(frames-round(duration*fps)) <= 1
    assert not list(tmp_path.glob('.parallel-video-*'))
    assert jobs[1].completion_metadata['actual_encoder'] == 'h264_nvenc'


def test_parallel_failure_preserves_original_file_and_failure_type(tmp_path, fixture, monkeypatch):
    import twobyteasr.exports.parallel_video_export as parallel
    app, ffmpeg, project = fixture
    ass = tmp_path/'captions.ass'; write_export_ass(project, ass)
    output = tmp_path/'existing.mp4'; output.write_bytes(b'existing verified video')
    job = RenderJob(project.media.path, str(ass), str(output), RenderSettings(encoder='h264_nvenc', fps=30),
        duration_seconds=6, overwrite_existing=True, export_context={'parallel_segments':2})
    monkeypatch.setattr(parallel, '_segment_metadata', lambda *a, **kw: (_ for _ in ()).throw(RuntimeError('fixture segment failure')))
    with pytest.raises(RuntimeError, match='fixture segment failure'):
        run_render_job(ffmpeg, job)
    assert output.read_bytes() == b'existing verified video'
    assert job.completion_metadata == {}
    assert not list(tmp_path.glob('.parallel-video-*'))


def test_parallel_cancel_stops_children_and_never_publishes(tmp_path, fixture):
    app, ffmpeg, project = fixture
    ass = tmp_path/'captions.ass'; write_export_ass(project, ass)
    job = RenderJob(project.media.path, str(ass), str(tmp_path/'cancelled.mp4'),
        RenderSettings(encoder='h264_nvenc', fps=30), duration_seconds=6,
        export_context={'parallel_segments':2})
    cancelled = threading.Event()
    timer = threading.Timer(.15, cancelled.set)
    timer.start()
    try:
        with pytest.raises(InterruptedError):run_render_job(ffmpeg, job, cancelled=cancelled.is_set)
    finally:timer.cancel()
    assert not Path(job.output_path).exists() and not list(tmp_path.glob('.parallel-video-*'))


def test_fractional_clock_partitions_cover_every_frame_exactly_once():
    parts = frame_partitions(3600.123, 60000/1001)
    assert parts[0][0] == 0 and parts[0][1] == parts[1][0]
    assert parts[-1][1] == 215792


@pytest.mark.parametrize('staging',['off','force'])
def test_unchanged_copy_audio_preserves_compressed_packets_and_pcm(tmp_path,fixture,staging):
    app,ffmpeg,project=fixture
    ass=tmp_path/'copy.ass';write_export_ass(project,ass)
    job=RenderJob(project.media.path,str(ass),str(tmp_path/'copy.mp4'),
        RenderSettings(encoder='h264_nvenc',preset='p4',width=320,height=180,fps=30,audio_codec='copy'),
        duration_seconds=6,video_graph=capture_video_graph(project),export_context={'parallel_segments':2,'audio_source_staging':staging})
    run_render_job(ffmpeg,job)
    assert np.array_equal(audio(project.media.path),audio(job.output_path))
    def packets(path):
        with av.open(str(path)) as container:
            return [bytes(p) for p in container.demux(audio=0) if p.size]
    assert packets(project.media.path)==packets(job.output_path)
    assert job.completion_metadata['parallel_audio']['mode']=='source_stream_copy'
    if staging=='force':assert job.completion_metadata['parallel_audio_source']['enabled']


def test_staged_source_keeps_the_existing_rate_gain_and_continuous_mix(tmp_path,fixture):
    app,ffmpeg,project=fixture
    ass=tmp_path/'mix.ass';write_export_ass(project,ass)
    graph=capture_video_graph(project)
    graph['audio_mix'][0].update(gain_db=-6.,playback_rate=1.25)
    jobs=[]
    for staging in ('off','force'):
        job=RenderJob(project.media.path,str(ass),str(tmp_path/f'mix-{staging}.mp4'),
            RenderSettings(encoder='h264_nvenc',fps=30,audio_codec='aac'),duration_seconds=4,
            video_graph=graph,export_context={'parallel_segments':2,'audio_source_staging':staging})
        run_render_job(ffmpeg,job);jobs.append(job)
    assert np.array_equal(audio(jobs[0].output_path),audio(jobs[1].output_path))
    assert jobs[1].completion_metadata['parallel_audio_source']['enabled']


def test_cancel_during_source_staging_preserves_original_and_cleans_process(tmp_path,fixture,monkeypatch):
    import twobyteasr.exports.parallel_audio_export as module
    import twobyteasr.rendering.advanced_renderer as renderer
    app,ffmpeg,project=fixture
    source_builder=module.audio_source_staging_plan
    def slow(*args,**kwargs):
        plan,decision=source_builder(*args,**kwargs)
        plan['command'].insert(plan['command'].index('-i'),'-re')
        return plan,decision
    monkeypatch.setattr(module,'audio_source_staging_plan',slow)
    event=threading.Event();original=renderer._run_streaming_process
    def run(command,**kwargs):
        if kwargs.get('purpose')=='parallel export audio source staging':
            kwargs['on_line']=lambda line:event.set() if line.startswith('progress=') else None
        return original(command,**kwargs)
    monkeypatch.setattr(renderer,'_run_streaming_process',run)
    output=tmp_path/'original.mp4';output.write_bytes(b'previous verified movie')
    ass=tmp_path/'stage-cancel.ass';write_export_ass(project,ass)
    job=RenderJob(project.media.path,str(ass),str(output),
        RenderSettings(encoder='h264_nvenc',fps=30,audio_codec='aac'),duration_seconds=6,
        video_graph=capture_video_graph(project),overwrite_existing=True,
        export_context={'parallel_segments':2,'audio_source_staging':'force'})
    with pytest.raises(InterruptedError):run_render_job(ffmpeg,job,cancelled=event.is_set)
    assert output.read_bytes()==b'previous verified movie'
    assert not list(tmp_path.glob('.parallel-video-*'))


def test_cancel_while_continuous_audio_is_still_running_cleans_its_process(tmp_path,fixture,monkeypatch):
    import psutil
    import twobyteasr.exports.parallel_audio_export as module
    app,ffmpeg,project=fixture
    original=module.continuous_audio_command
    def slow_audio(*args,**kwargs):
        plan=original(*args,**kwargs)
        plan['command'].insert(plan['command'].index('-i'),'-re')
        return plan
    monkeypatch.setattr(module,'continuous_audio_command',slow_audio)
    ass=tmp_path/'cancel-audio.ass';write_export_ass(project,ass)
    job=RenderJob(project.media.path,str(ass),str(tmp_path/'cancel-audio.mp4'),
        RenderSettings(encoder='h264_nvenc',fps=30,audio_codec='aac'),duration_seconds=6,
        video_graph=capture_video_graph(project),export_context={'parallel_segments':2})
    before={p.pid for p in psutil.Process().children(recursive=True)}
    event=threading.Event();timer=threading.Timer(.7,event.set);timer.start()
    try:
        with pytest.raises(InterruptedError):run_render_job(ffmpeg,job,cancelled=event.is_set)
    finally:timer.cancel()
    assert not Path(job.output_path).exists() and not list(tmp_path.glob('.parallel-video-*'))
    assert not [p.pid for p in psutil.Process().children(recursive=True) if p.pid not in before and p.name()=='ffmpeg.exe']


def test_exhausted_nvenc_sessions_retry_single_and_record_actual_selection(tmp_path,fixture,monkeypatch):
    import twobyteasr.exports.parallel_video_export as module
    app,ffmpeg,project=fixture
    monkeypatch.setattr(module,'render_parallel_native',lambda *a,**k:(_ for _ in ()).throw(RuntimeError('OpenEncodeSessionEx failed: out of memory (10)')))
    ass=tmp_path/'retry.ass';write_export_ass(project,ass)
    job=RenderJob(project.media.path,str(ass),str(tmp_path/'retry.mp4'),
        RenderSettings(encoder='h264_nvenc',fps=30,audio_codec='aac'),duration_seconds=6,
        video_graph=capture_video_graph(project),export_context={'parallel_segments':2})
    run_render_job(ffmpeg,job)
    assert Path(job.output_path).is_file()
    assert job.completion_metadata['parallel_segments']==1
    assert job.export_context['parallel_decision']['segments']==1


@pytest.mark.parametrize('graph,size', [(True, (640, 360)), (False, (320, 180))])
def test_two_session_export_shows_the_first_segment_while_encoding(tmp_path, fixture, graph, size):
    """The export page's picture stayed empty for the whole encode on the two-session route.

    A resized output (or a source that is not an MP4 on a local disk) does not take the GPU window route,
    so these two jobs are the plain two-session route with and without a timeline graph."""
    app, ffmpeg, project = fixture
    ass = tmp_path/'captions.ass'; write_export_ass(project, ass, fps=30)
    frames, notices = [], []
    job = RenderJob(project.media.path, str(ass), str(tmp_path/'preview.mp4'),
        RenderSettings(encoder='h264_nvenc', preset='p4', quality_mode='cq', quality=12,
            width=size[0], height=size[1], fps=30, audio_codec='aac'),
        duration_seconds=6, video_graph=capture_video_graph(project) if graph else None,
        export_context={'parallel_segments':2},
        preview_callback=lambda image, ms, phase: frames.append((ms, phase, image.width(), image.height())))
    run_render_job(ffmpeg, job, progress=lambda data: notices.append(data.get('notice')))
    assert job.completion_metadata['parallel_segments'] == 2
    assert frames, 'no processed frame reached the page during the encode'
    # Segment 0 covers the first half; its sampled frames carry project time and the output size.
    assert 'native_windows' not in job.export_context
    assert all(0 <= ms <= 3000 and (w, h) == size for ms, _phase, w, h in frames)
    assert {phase for _ms, phase, _w, _h in frames} == {'第 1 段画面（共 2 段同时压制）'}
    assert not any('完成后显示成片预览' in (text or '') for text in notices)
    with av.open(job.output_path) as media:
        assert abs(sum(1 for _ in media.decode(video=0))-180) <= 1
    assert not list(tmp_path.glob('.parallel-video-*'))


def test_reserved_header_is_bounded_and_tracks_packet_budget():
    from twobyteasr.exports.parallel_video_export import reserved_moov_bytes
    assert reserved_moov_bytes(8, 30) == 0
    assert 18*1024**2 <= reserved_moov_bytes(3600, 30) <= 24*1024**2
    assert reserved_moov_bytes(3600, 60) > reserved_moov_bytes(3600, 30)
    assert reserved_moov_bytes(360000, 60) == 0


@pytest.mark.parametrize('tiny_reserve', [False, True])
def test_reserved_moov_is_playable_and_insufficient_space_retries_safely(tmp_path, fixture, monkeypatch, tiny_reserve):
    import json
    import struct
    import twobyteasr.exports.parallel_video_export as parallel
    app, ffmpeg, project = fixture
    import twobyteasr.rendering.advanced_renderer as renderer
    runner = renderer._run_streaming_process
    def paced_mux(command, **kwargs):
        if kwargs.get('purpose') == 'parallel export final mux':
            command = list(command)
            index = command.index('-f')
            command[index:index] = ['-readrate','20']
        return runner(command, **kwargs)
    monkeypatch.setattr(renderer, '_run_streaming_process', paced_mux)
    ass = tmp_path/'captions.ass'; write_export_ass(project, ass)
    if tiny_reserve:monkeypatch.setattr(parallel, 'reserved_moov_bytes', lambda *args: 1024)
    # A real 6s clip followed by the existing graph's black/silent tail creates
    # a 60s sample-table budget without a costly high-resolution test fixture.
    job = RenderJob(project.media.path, str(ass), str(tmp_path/'reserved.mp4'),
        RenderSettings(encoder='h264_nvenc', preset='p4', fps=30, audio_codec='aac'),
        duration_seconds=60, video_graph=capture_video_graph(project), export_context={'parallel_segments':2})
    run_render_job(ffmpeg, job)
    boxes = []
    with Path(job.output_path).open('rb') as stream:
        for _ in range(8):
            raw = stream.read(8)
            if len(raw) < 8:break
            size, kind = struct.unpack('>I4s', raw)
            boxes.append(kind)
            if kind == b'mdat':break
            if size == 1:
                size = struct.unpack('>Q', stream.read(8))[0]
                stream.seek(size-16, 1)
            else:stream.seek(size-8, 1)
    assert boxes.index(b'moov') < boxes.index(b'mdat')
    assert job.completion_metadata['parallel_temporary_media_bytes'] > Path(job.output_path).stat().st_size
    events = Path(job.export_context['diagnostics_path'])/'processes.jsonl'
    retries = [json.loads(line) for line in events.read_text('utf8').splitlines() if '"event": "mux_retry"' in line]
    assert bool(retries) == tiny_reserve
    assert job.completion_metadata['parallel_mux_early_released_bytes'] > 0
    assert bool(job.completion_metadata.get('parallel_mux_rebuilt_segments')) == tiny_reserve


def test_ass_fade_continues_across_the_segment_boundary(tmp_path, fixture):
    app, ffmpeg, project = fixture
    project.cues[1].end_ms = 4200
    ass = tmp_path/'fade.ass'; write_export_ass(project, ass)
    ass.write_text(ass.read_text('utf-8-sig').replace('CROSS SEAM', r'{\fad(600,200)}CROSS SEAM'), encoding='utf-8-sig')
    jobs = []
    for count in (1,2):
        job = RenderJob(project.media.path, str(ass), str(tmp_path/f'fade-{count}.mp4'),
            RenderSettings(encoder='h264_nvenc', preset='p4', quality=12, width=320, height=180,
                           fps=30, audio_codec='none'), duration_seconds=6,
            video_graph=capture_video_graph(project), export_context={'parallel_segments':count})
        run_render_job(ffmpeg, job)
        with av.open(job.output_path) as media:
            jobs.append({round(float(f.pts*f.time_base)*30):f.to_ndarray(format='rgb24') for f in media.decode(video=0)})
    opaque = jobs[0][105]
    glyph = (opaque[:,:,0]>150)&(opaque[:,:,1]<100)&(opaque[:,:,2]<100)
    assert np.count_nonzero(glyph)>10
    for frame in (89,90,92,96,99):
        assert np.abs(jobs[0][frame].astype(float)-jobs[1][frame].astype(float))[glyph].mean()<8


@pytest.mark.parametrize('change_source',[False,True])
def test_consumed_segment_cancel_or_changed_source_never_replaces_old_output(tmp_path,fixture,monkeypatch,change_source):
    import os
    import twobyteasr.exports.parallel_video_export as parallel
    import twobyteasr.rendering.advanced_renderer as renderer
    app,ffmpeg,project=fixture
    event=threading.Event();release=parallel.release_private_media;runner=renderer._run_streaming_process
    def consumed(path,role,reason):
        result=release(path,role,reason)
        if result and role=='consumed_video_segment':
            if change_source:
                source=Path(project.media.path);stat=source.stat()
                os.utime(source,ns=(stat.st_atime_ns,stat.st_mtime_ns+1000000000))
            else:event.set()
        return result
    def paced(command,**kwargs):
        if kwargs.get('purpose')=='parallel export final mux':
            command=list(command);index=command.index('-f');command[index:index]=['-readrate','20']
        return runner(command,**kwargs)
    monkeypatch.setattr(parallel,'release_private_media',consumed)
    monkeypatch.setattr(renderer,'_run_streaming_process',paced)
    if change_source:monkeypatch.setattr(parallel,'reserved_moov_bytes',lambda *a:1024)
    ass=tmp_path/'captions.ass';write_export_ass(project,ass)
    output=tmp_path/'old.mp4';output.write_bytes(b'previous verified movie')
    job=RenderJob(project.media.path,str(ass),str(output),
        RenderSettings(encoder='h264_nvenc',preset='p4',fps=30,audio_codec='aac'),
        duration_seconds=60,video_graph=capture_video_graph(project),overwrite_existing=True,
        export_context={'parallel_segments':2})
    with pytest.raises(RuntimeError if change_source else InterruptedError):
        run_render_job(ffmpeg,job,cancelled=event.is_set)
    assert output.read_bytes()==b'previous verified movie'
    assert not list(tmp_path.glob('.parallel-video-*'))


def test_unused_offline_pool_asset_does_not_block_parallel_export(tmp_path,fixture):
    from copy import deepcopy
    app,ffmpeg,project=fixture
    graph=capture_video_graph(project)
    unused=deepcopy(graph['media_pool'][0])
    unused.update(asset_id='offline-unused',canonical_source=str(tmp_path/'missing.mp4'))
    graph['media_pool'].append(unused)
    ass=tmp_path/'captions.ass';write_export_ass(project,ass)
    job=RenderJob('',str(ass),str(tmp_path/'out.mp4'),
        RenderSettings(encoder='h264_nvenc',preset='p4',fps=30,audio_codec='none'),
        duration_seconds=6,direct_video_graph=graph,export_context={'parallel_segments':2})
    run_render_job(ffmpeg,job)
    assert Path(job.output_path).is_file()


@pytest.mark.parametrize('static, expected', [(False, [4, 3, 2, 1]), (True, [4, 3, 2, 1])])
def test_4k_pressure_reduces_one_worker_per_attempt(monkeypatch, static, expected):
    from twobyteasr.exports import parallel_video_export as module
    job = RenderJob('a.mp4', '', 'b.mp4', RenderSettings(width=3840, height=2160, encoder='h264_nvenc'),
                    export_context={'parallel_decision': {'segments': 4}})
    if static:
        job.export_context['static_cuda'] = {'workers': 4}
        job.completion_metadata['caption_route'] = {'segments': 4}
    calls = []
    def render(ffmpeg, current, **kwargs):
        lanes = current.export_context['parallel_decision']['segments']
        calls.append(lanes)
        if lanes > expected[-1]:
            raise RuntimeError('cuMemAlloc: CUDA_ERROR_OUT_OF_MEMORY')
        return current.output_path
    monkeypatch.setattr(module, '_render_segments', render)
    assert module.render_parallel_native('ffmpeg', job) == 'b.mp4'
    assert calls == expected
    assert job.completion_metadata['parallel_segments'] == expected[-1]
    if static:
        assert job.completion_metadata['caption_route']['segments'] == expected[-1]


@pytest.mark.parametrize('reason, cancelled', [('disk full', False), ('invalid data', False),
                                                ('OpenEncodeSessionEx failed: unsupported device', False),
                                                ('CUDA_ERROR_OUT_OF_MEMORY', True)])
def test_4k_retry_never_masks_cancel_io_or_media_errors(monkeypatch, reason, cancelled):
    from twobyteasr.exports import parallel_video_export as module
    job = RenderJob('a.mp4', '', 'b.mp4', RenderSettings(width=3840, height=2160, encoder='h264_nvenc'),
                    export_context={'parallel_decision': {'segments': 4}})
    def fail(*args, **kwargs):
        raise RuntimeError(reason)
    monkeypatch.setattr(module, '_render_segments', fail)
    with pytest.raises(RuntimeError, match=reason):
        module.render_parallel_native('ffmpeg', job, cancelled=lambda: cancelled)
    assert job.export_context['parallel_decision']['segments'] == 4
