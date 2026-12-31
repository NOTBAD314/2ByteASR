"""Packet identity and routing through native FFmpeg, no source re-encode."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import subprocess

import av
import pytest

from tests.test_packet_merge import hashes
from tests.test_precise_delivery import job_for, run_render_job
from twobyteasr.exports.whole_remux import try_whole


def ff(*args):
    executable = shutil.which('ffmpeg')
    if not executable:
        pytest.skip('requires local ffmpeg')
    subprocess.run([executable, '-nostdin', '-v', 'error', *args], check=True, timeout=15)


@pytest.fixture(scope='module')
def sample_mkv(tmp_path_factory):
    directory = tmp_path_factory.mktemp("无损测试 # '")
    source = directory / 'a.mp4'
    target = directory / 'b.mkv'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=6.4',
       '-f', 'lavfi', '-i', 'sine=r=48000:d=6.4', '-f', 'lavfi', '-i', 'sine=f=880:r=48000:d=6.4',
       '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:v', 'libx264', '-c:a', 'aac', source)
    ff('-i', source, '-map', '0', '-c', 'copy', target)
    return target


def video_job(source, output):
    with av.open(str(source)) as movie:
        video = movie.streams.video[0]
        duration = round(movie.duration / 1000)
        size = (video.width, video.height)
        rate = float(video.average_rate)
        codec = video.codec_context.name
    job = job_for(source, output, [(source, 0, duration)], 'lossless')
    job.video_graph.update(width=size[0], height=size[1], fps=rate)
    job.settings.container = output.suffix[1:]
    job.settings.codec = codec
    return job


def native(job):
    return try_whole(shutil.which('ffmpeg'), job, job.video_graph, Path(job.output_path),
                     lambda: False, lambda _: None)


def packets(path, n):
    with av.open(str(path)) as source:
        return [bytes(p) for p in source.demux(source.streams.audio[n]) if p.size]


@pytest.mark.parametrize('extension', ['mp4', 'mkv'])
def test_native_container(sample_mkv, tmp_path, extension):
    output = tmp_path/('test.'+extension)
    job = video_job(sample_mkv, output)
    job.video_graph['audio_mix'][0]['stream_index'] = 1
    run_render_job(shutil.which('ffmpeg'), job)
    stats = job.completion_metadata['packet_export']
    audio = stats['audio']
    assert stats['copied_packets'] == 192 and stats['encoded_frames'] == 0 and audio == 'copy'
    assert hashes(output) == hashes(sample_mkv)
    assert packets(output, 0) == packets(sample_mkv, 1)
    with av.open(str(output)) as movie:
        assert len(movie.streams.audio) == 1
        v = movie.streams.video[0]
        assert abs(float(v.start_time*v.time_base)-stats['video_start']) < .002


def test_separate_streams_only_by_request(sample_mkv, tmp_path):
    output = tmp_path/'test.mp4'
    job = video_job(sample_mkv, output)
    layers = job.video_graph['audio_mix']
    layers.append(dict(deepcopy(layers[0]), stream_index=1))
    assert native(job) is None
    job.export_context['preserve_audio_streams'] = True
    run_render_job(shutil.which('ffmpeg'), job)
    stats = job.completion_metadata['packet_export']
    assert stats['audio_count'] == 2 and stats['audio'] == 'copy'
    assert all(packets(output, i) == packets(sample_mkv, i) for i in (0, 1))


def test_vfr_identity(tmp_path):
    source = tmp_path/'vfr.mp4'
    output = tmp_path/'result.mp4'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=5',
       '-vf', r'select=not(eq(mod(n\,3)\,1))', '-fps_mode', 'vfr', '-c:v', 'libx264', source)
    job = video_job(source, output)
    job.video_graph['audio_mix'] = []
    job.settings.fps = 30
    assert native(job) is None
    job.settings.fps = 0
    assert native(job)[1] == 'none'
    assert hashes(source) == hashes(output)
    def pts(path):
        with av.open(str(path)) as movie:
            return [frame.pts*frame.time_base for frame in movie.decode(video=0)]
    assert pts(source) == pts(output)


@pytest.mark.skipif(not os.getenv('PRECISE_LOCAL_SHORT'), reason='opt-in isolated short HEVC excerpt')
def test_real_hevc(tmp_path):
    source = Path(os.environ['PRECISE_LOCAL_SHORT'])
    output = tmp_path/'hevc.mp4'
    job = video_job(source, output)
    assert 5 <= job.duration_seconds <= 30 and job.settings.codec == 'hevc'
    run_render_job(shutil.which('ffmpeg'), job)
    stats = job.completion_metadata['packet_export']
    audio = stats['audio']
    assert stats['encoded_frames'] == 0 and stats['codec'] == 'hevc'
    assert hashes(output) == hashes(source)
    print(stats, audio)


def test_gain_keeps_audio_pts_holes(tmp_path):
    import numpy as np
    source = tmp_path/'gap.mp4'
    output = tmp_path/'result.mp4'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=5',
       '-f', 'lavfi', '-i', 'sine=r=48000:d=5', '-af', r'aselect=not(between(t\,1\,2))',
       '-c:v', 'libx264', '-c:a', 'aac', source)
    job = video_job(source, output)
    job.video_graph['audio_mix'][0]['project_gain_db'] = -6
    assert native(job)[1] == 'mix'
    assert hashes(source) == hashes(output)
    with av.open(str(output)) as movie:
        audio = np.concatenate([f.to_ndarray()[0] for f in movie.decode(audio=0)])
        hz = movie.streams.audio[0].rate
        assert np.max(abs(audio[int(hz*1.2):int(hz*1.8)])) < .005
        assert .05 < np.max(abs(audio[hz*4:int(hz*4.5)])) < .085


def test_identity_audio_requests_keep_payload(sample_mkv, tmp_path):
    output = tmp_path/'identity.mp4'
    job = video_job(sample_mkv, output)
    layer = job.video_graph['audio_mix'][0]
    layer.update(gain_db=-6, project_gain_db=6)
    job.settings.audio_channels = 1
    job.settings.audio_sample_rate = 48000
    run_render_job(shutil.which('ffmpeg'), job)
    assert job.completion_metadata['packet_export']['audio'] == 'copy'
    assert packets(output, 0) == packets(sample_mkv, 0)


def test_single_gain_filter_and_conversion_guards(sample_mkv, tmp_path):
    from twobyteasr.exports.whole_remux import _audio
    from twobyteasr.exports.precise_export import probe_streams, picture_parts
    job = video_job(sample_mkv, tmp_path/'filtered.mp4')
    graph = job.video_graph
    layer = graph['audio_mix'][0]
    parts = picture_parts(job, graph, allow_whole=True)
    streams, _, _ = probe_streams(shutil.which('ffmpeg'), sample_mkv, lambda: False)

    def plan():
        return _audio(job, graph, parts, streams[1:])

    layer.update(gain_db=-3, project_gain_db=-3)
    mode, args, _ = plan()
    af = args[args.index('-af') + 1]
    assert mode == 'mix' and af.count('volume=') == 1
    assert 'volume=0.501187' in af and 'async=1' in af
    layer.update(gain_db=0, project_gain_db=0)
    job.settings.audio_channels = 2
    mode, args, _ = plan()
    assert mode == 'mix' and '-ac' in args and 'volume=' not in args[args.index('-af') + 1]
    job.settings.audio_channels = 0
    job.settings.audio_sample_rate = 44100
    assert plan()[0] == 'mix'
    job.settings.audio_sample_rate = 0
    job.settings.audio_codec = 'aac'
    assert plan()[0] == 'mix'
    job.settings.audio_codec = 'copy'
    layer['audio_envelopes'] = [{'gain_db': -3}]
    assert plan() is None
