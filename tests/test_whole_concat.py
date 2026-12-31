"""Whole Matroska AVC inputs retain their compressed payloads and display clock."""
from fractions import Fraction
import shutil

import av
import pytest

from tests.test_packet_merge import hashes
from tests.test_precise_delivery import job_for, run_render_job
from tests.test_whole_remux import ff
from twobyteasr.exports.whole_concat import try_concat


@pytest.fixture(scope='module')
def sources(tmp_path_factory):
    folder = tmp_path_factory.mktemp('MKV合并')
    files = [folder/f"片 {i} '.mkv" for i in range(2)]
    for i, path in enumerate(files):
        ff('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=5',
           '-f', 'lavfi', '-i', f'sine=f={440+220*i}:r=48000:d=5',
           '-vf', f'hue=h={i*120}', '-c:v', 'libx264', '-g', '30', '-bf', '3', '-c:a', 'aac', path)
    return files


def execute(job, output, *, inspect=False):
    return try_concat(shutil.which('ffmpeg'), job, job.video_graph, output, lambda: False,
                      lambda _: None, inspect_only=inspect)


@pytest.mark.parametrize('audio', ['copy', 'none'])
def test_two_mkv(sources, tmp_path, audio):
    target = tmp_path/'concat.mp4'
    job = job_for(sources[0], target, [(p, 0, 5000) for p in sources], 'lossless')
    job.settings.audio_codec = audio
    plan = execute(job, None, inspect=True)
    assert plan and plan['pending_packet_checks'] and plan['seam_frames'] == [150]
    run_render_job(shutil.which('ffmpeg'), job)
    stats = job.completion_metadata['packet_export']
    assert stats['strategy'] == plan['strategy']
    assert job.completion_metadata['validation']['mode'] == 'smart'
    mode = stats['audio']
    assert mode == ('mix' if audio == 'copy' else 'none')
    assert stats['copied_packets'] == 300 and not stats['encoded_frames']
    assert hashes(target) == hashes(sources[0]) + hashes(sources[1])
    assert hashes(target, decode=True) == hashes(sources[0], decode=True) + hashes(sources[1], decode=True)
    with av.open(str(target)) as mux:
        assert bool(mux.streams.audio) == (mode == 'mix')
        for index, frame in enumerate(mux.decode(video=0)):
            assert frame.pts*frame.time_base == Fraction(index, 30)


def test_reject_partial_or_change(sources, tmp_path):
    job = job_for(sources[0], tmp_path/'bad.mp4', [(p, 0, 4900) for p in sources], 'lossless')
    assert execute(job, None, inspect=True) is None
    altered = tmp_path/'changed.mkv'
    ff('-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=30:d=5', '-c:v', 'libx264', '-bf', '0', altered)
    job = job_for(sources[0], tmp_path/'bad2.mp4', [(p, 0, 5000) for p in (sources[0], altered)])
    assert execute(job, None, inspect=True) is None
