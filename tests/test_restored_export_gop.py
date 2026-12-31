"""Returning to 1x must not make a continuous video GOP ineligible for reuse."""
from fractions import Fraction
import shutil

import av
import pytest

from tests.test_precise_clock import frame_ids, make
from tests.test_precise_delivery import job_for
from twobyteasr.exports.precise_clock import quantize_edits
from twobyteasr.exports.precise_export import inspect_plan
from twobyteasr.exports.studio_render import run_render_job


def test_join_only_adjacent_frames_of_one_source():
    parts = [('a', 0, .5), ('a', .5, 1), ('a', 1.5, 2),
             ('b', 2, 2.5), ('b', 2, 2.5)]
    edits = [(Fraction(1, 2), Fraction(1))] * len(parts)
    actual, retimes = quantize_edits(parts, Fraction(60), timing=edits)
    assert actual == [('a', 0., 1.), *parts[2:]]
    assert not retimes


def packets(path):
    with av.open(str(path)) as movie:
        return [data for _, data in sorted((p.pts, bytes(p)) for p in movie.demux(video=0) if p.size)]


@pytest.mark.parametrize('split', [False, True])
def test_original_speed_reuses_closed_gop_across_razor(tmp_path, split):
    fps = Fraction(30000, 1001)
    source = tmp_path/'capture.mp4'
    make(source, fps, options=('-crf', '17'))
    # The actual adjacent pictures are [29,59) and [59,65).
    # Only their union contains the full [30,60) closed GOP.
    spans = ([(source, 1000, 2000), (source, 2000, 2200)] if split
             else [(source, 1000, 2200)])
    job = job_for(source, tmp_path/'result.mp4', spans)
    job.video_graph.update(fps=float(fps), audio_mix=[])
    job.settings.audio_codec = 'none'
    ffmpeg = shutil.which('ffmpeg')
    plan = inspect_plan(ffmpeg, job, job.video_graph)
    assert plan['strategy'] == 'SMART_RENDER'
    assert (plan['copied_packets'], plan['encoded_frames']) == (30, 6)
    output = run_render_job(ffmpeg, job)
    stats = job.completion_metadata['packet_export']
    assert stats['copied_packets'] == 30 and stats['encoded_frames'] == 6
    assert stats['edge_crf'] == job.settings.quality == 20
    assert 'qpmax=20' in stats['edge_x264_params'].split(':')
    assert frame_ids(output) == list(range(29, 65))
    before, after = packets(source), packets(output)
    assert after[1:31] == before[30:60]
    assert len(after) == 36
