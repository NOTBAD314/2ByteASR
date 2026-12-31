"""Inspect encoded source numbers across retime and VFR with the real delivery graph."""
from bisect import bisect_right
from fractions import Fraction
import math

import av
import numpy as np
import pytest

from twobyteasr.exports.cut_frames import GUARD, HALF
from twobyteasr.exports.export_filtergraph import compile_video_filtergraph
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


def _frame_id(values):
    return sum(1 << i for i in range(8) if values[18, 10 + 20*i] > 175)


@pytest.mark.parametrize('rate,source_rate,vfr', [
    ('24000/1001', '24000/1001', False), ('30000/1001', '30000/1001', False),
    ('60', '60', False), ('30', '60', True)])
def test_retimed_mp4_preview_and_export_share_the_covering_frame(tmp_path, rate, source_rate, vfr):
    source = tmp_path / 'marked.mp4'
    ffmpeg = str(ffmpeg_tool())
    filters = ["select='not(eq(mod(n,7),1)+eq(mod(n,7),4)+eq(mod(n,7),5))'"] if vfr else []
    filters.extend(f"drawbox=x={20*i}:y=10:w=18:h=18:color=white:t=fill:enable='bitand(n,{1<<i})'"
                   for i in range(8))
    run_hidden_subprocess([ffmpeg, '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
                           f'color=black:s=160x90:r={source_rate}:d=3', '-vf', ','.join(filters),
                           '-fps_mode', 'vfr', '-c:v', 'libx264', '-threads', '2', '-bf', '2', str(source)],
                          purpose='numbered motion for the retime cut', timeout=20, capture_output=True, check=True)
    starts = []
    with av.open(str(source)) as media:
        for n, frame in enumerate(media.decode(video=0)):
            assert _frame_id(frame.to_ndarray(format='gray')) == n
            starts.append(frame.pts*frame.time_base)
    assert starts[0] == 0
    if vfr:
        assert len(set(b-a for a, b in zip(starts, starts[1:]))) > 1
    project = SubtitleProject(StudioMedia(str(source), duration_ms=3000, width=160, height=90))
    project.validate()
    graph = capture_video_graph(project)
    graph['video_tracks'][0]['clips'][0].update(source_in_ms=313, source_out_ms=1813,
        timeline_in_ms=0, timeline_out_ms=2000, playback_rate=.75)
    graph['duration_ms'] = 2000
    settings = RenderSettings(encoder='libx264', width=160, height=90, fps=float(Fraction(rate)), audio_codec='none')
    job = RenderJob(str(source), '', str(tmp_path/'out.mp4'), settings, start_seconds=.405, duration_seconds=.52,
                    direct_video_graph=graph, export_context={'delivery_mode': 'full'})
    args = compile_video_filtergraph(ffmpeg, job, 'null')
    raw = run_hidden_subprocess([ffmpeg, '-nostdin', '-v', 'error', *args,
                                 '-pix_fmt', 'gray', '-f', 'rawvideo', '-'],
                                purpose='read every sampled delivery frame', capture_output=True, timeout=20, check=True)
    frames = np.frombuffer(raw.stdout, np.uint8).reshape(-1, 90, 160)
    assert len(frames) >= math.floor(Fraction(rate)*Fraction(52, 100))
    for i, frame in enumerate(frames):
        stamp = Fraction(313, 1000) + (Fraction(405, 1000) + i/Fraction(rate))*Fraction(3, 4)
        expected = bisect_right(starts, stamp+HALF+GUARD)-1
        assert _frame_id(frame) == expected, (i, stamp, expected, _frame_id(frame))
