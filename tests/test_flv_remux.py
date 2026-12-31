"""Exercise the Studio FLV route with actual timestamps, not nominal file length."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess

import av
import pytest

from tests.test_precise_delivery import job_for
from twobyteasr.exports.avc_timing import units
from twobyteasr.exports.precise_export import inspect_plan
from twobyteasr.exports.studio_render import run_render_job

FF = shutil.which('ffmpeg')
pytestmark = pytest.mark.skipif(not FF, reason='ffmpeg required')


@pytest.fixture(scope='module')
def sample(tmp_path_factory):
    path = tmp_path_factory.mktemp('live') / '直播测试.flv'
    subprocess.run([FF, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=60:d=6',
                    '-f', 'lavfi', '-i', 'sine=r=48000:d=6', '-c:v', 'libx264', '-g', '120',
                    '-sc_threshold', '0', '-c:a', 'aac', str(path)], check=True, timeout=15)
    return path


def delivery(output, spans, gain=0, size=(320, 180)):
    job = job_for(spans[0][0], output, spans, 'lossless', gain)
    job.video_graph.update(width=size[0], height=size[1], fps=60)
    job.settings.container = output.suffix[1:]
    return job


def payloads(path, first, count, audio=False):
    result = []
    with av.open(str(path), timeout=4) as src:
        stream = src.streams.audio[0] if audio else src.streams.video[0]
        for i, packet in enumerate(src.demux(stream)):
            if i >= first + count:
                break
            if i >= first:
                data = bytes(packet)
                if not audio:
                    data = b''.join(n for n in units(data) if n[0] & 31 in (1, 5))
                assert data
                result.append(hashlib.sha256(data).digest())
    assert len(result) == count
    return result


def test_flv_physical_end_and_gain(sample, tmp_path):
    # FFmpeg's FLV records the absolute end 6033 ms, but playable time
    # starts at the AAC origin (12 ms). The video arrives 21 ms later.
    j = delivery(tmp_path/'gain.mp4', [(sample, 0, 6021)], -3)
    plan = inspect_plan(FF, j, j.video_graph)
    assert plan['pending_packet_checks']
    result = run_render_job(FF, j)
    stats = j.completion_metadata['packet_export']
    assert stats['flv'] and stats['video_start'] == .021 and stats['audio'] == 'mix'
    assert payloads(sample, 0, 360) == payloads(result, 0, 360)
    with av.open(str(result)) as mux:
        assert len(list(mux.decode(video=0))) == 360


def test_flv_concat(sample, tmp_path):
    j = delivery(tmp_path/'cut.mp4', [(sample, 0, 2021), (sample, 4021, 6021)])
    result = run_render_job(FF, j)
    assert payloads(result, 0, 240) == payloads(sample, 0, 120) + payloads(sample, 240, 120)
    with av.open(str(result)) as mux:
        assert abs(mux.duration/1e6-4.021) < .002
        assert len(list(mux.decode(video=0))) == 240


@pytest.mark.parametrize('kind', ['trim', 'tail', 'clock', 'missing', 'cancel'])
def test_fails_closed(kind, sample, tmp_path):
    source = tmp_path / 'bad.flv'
    data = bytearray(sample.read_bytes())
    if kind == 'tail':
        del data[-7:]
    if kind in ('clock', 'missing'):
        pos = 13
        while pos+15 < len(data):
            size = int.from_bytes(data[pos+1:pos+4], 'big')
            if data[pos] == 8 and int.from_bytes(data[pos+4:pos+7], 'big') > 500:
                if kind == 'clock':
                    data[pos+4:pos+7] = (1800).to_bytes(3, 'big')
                else:
                    del data[pos:pos+15+size]
                break
            pos += 15+size
    source.write_bytes(data)
    output = tmp_path/'bad.mp4'
    j = delivery(output, [(source, 0, 1921 if kind == 'trim' else 2021)])
    with pytest.raises(InterruptedError if kind == 'cancel' else ValueError):
        run_render_job(FF, j, cancelled=lambda: kind == 'cancel')
    assert not output.exists() and not list(tmp_path.glob('*.partial.mp4'))


@pytest.mark.skipif(not os.getenv('STUDIO_FLV_SOURCE_DIR'), reason='opt-in local recordings')
def test_bilibili_real(tmp_path):
    root = Path(os.environ['STUDIO_FLV_SOURCE_DIR'])
    a, b = [next(root.glob('2026-12-19 '+s+'*.flv')) for s in ('22-50-04','23-50-05')]
    for src, duration in ((a, 3600750), (b, 1528650)):
        j = delivery(tmp_path/'never.mp4', [(src, 0, duration)], size=(1920,1080))
        with pytest.raises(ValueError, match='最后显示帧'):
            inspect_plan(FF, j, j.video_graph)
    for ext in ('mp4', 'mkv'):
        j = delivery(tmp_path/f'copy.{ext}', [(b, 0, 8064)], size=(1920,1080))
        result = run_render_job(FF, j)
        assert payloads(b, 0, 480) == payloads(result, 0, 480)
        assert payloads(b, 0, 378, True) == payloads(result, 0, 378, True)
        with av.open(str(result)) as mux:
            video, audio = mux.streams.video[0], mux.streams.audio[0]
            assert float(video.start_time*video.time_base-audio.start_time*audio.time_base) == .064
    j = delivery(tmp_path/'join.mp4', [(a, 0, 6065), (b, 6064, 12064)], -3, (1920,1080))
    result = run_render_job(FF, j)
    assert payloads(result, 0, 720) == payloads(a, 0, 360) + payloads(b, 360, 360)
    with av.open(str(result)) as mux:
        times = [round(frame.time*1000) for frame in mux.decode(video=0)]
        assert times[0] == 65 and times[360] == 6065 and len(times) == 720
