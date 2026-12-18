"""Closed GOP reuse with local encoder receipts and real reordered video packets."""

from dataclasses import replace
from fractions import Fraction

import av
import pytest

from twobyteasr.exports import smart_gop as smart
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess


def test_only_copy_complete_gops_outside_transition_and_clip_edges():
    assert smart.timeline_runs(list(range(0, 421, 60)), [(0, 180, 15), (180, 360, 60)], [(155, 195)]) == [
        smart.Run(0, 45),
        smart.Run(45, 105, 60),
        smart.Run(105, 240),
        smart.Run(240, 360, 120),
    ]
    with pytest.raises(smart.GopUnavailable):
        smart.timeline_runs([0, 60, 120], [(0, 120, 0)], [(59, 61)])


def test_disallow_nonintegral_source_clock(tmp_path):
    project = SubtitleProject(StudioMedia(str(tmp_path / 'source.mp4'), duration_ms=2000))
    project.validate()
    graph = capture_video_graph(project)
    clips = graph['video_tracks'][0]['clips']
    job = RenderJob('', '', '', start_seconds=0.049, duration_seconds=1)
    with pytest.raises(smart.GopUnavailable, match='frame grid'):
        smart._intervals(graph, clips, job, Fraction(60))


def packets(path):
    with av.open(str(path)) as mux:
        (video,) = mux.streams.video
        result = {p.pts * p.time_base * 60: bytes(p) for p in mux.demux(video) if p.size}
        assert sorted(result) == list(range(video.frames))
        return result


@pytest.mark.parametrize('bframes', [0, 2])
def test_real_idr_edges_and_automatic_receipt(tmp_path, monkeypatch, bframes):
    monkeypatch.setattr(smart, '_receipts', smart.OrderedDict())
    tool = ffmpeg_tool()
    source = tmp_path / 'input.mp4'
    sealed = tmp_path / 'verified.mp4'
    target = tmp_path / 'trimmed.mp4'
    run_hidden_subprocess(
        [
            str(tool),
            '-v',
            'error',
            '-f',
            'lavfi',
            '-i',
            'testsrc2=s=320x180:r=60:d=5',
            '-c:v',
            'libx264',
            '-preset',
            'ultrafast',
            '-threads',
            '1',
            '-color_range',
            'tv',
            '-colorspace',
            'bt709',
            '-color_primaries',
            'bt709',
            '-color_trc',
            'bt709',
            str(source),
        ],
        purpose='create smart cut timing fixture',
        timeout=15,
        check=True,
    )
    settings = RenderSettings(
        encoder='libx264',
        preset='veryfast',
        width=320,
        height=180,
        fps=60,
        audio_codec='none',
        gop=60,
        b_frames=bframes,
    )
    initial = RenderJob(str(source), '', str(sealed), settings, 0, 5, export_context={'seal_smart_gop': True})
    run_render_job(tool, initial)
    assert smart.has_receipts()
    project = SubtitleProject(StudioMedia(str(sealed), duration_ms=5000, width=320, height=180))
    project.validate()
    job = RenderJob(
        str(sealed), '', str(target), settings, 0.25, 4.5, direct_video_graph=capture_video_graph(project)
    )
    assert smart.attempt(tool, replace(job, settings=replace(settings, quality=27))) is None
    assert smart.attempt(tool, replace(job, ass_path='captions.ass')) is None
    run_render_job(tool, job)
    old, new = packets(sealed), packets(target)
    assert len(new) == 270
    assert all(new[i - 15] == old[i] for i in range(60, 240))
    graph = capture_video_graph(project)
    (track,) = graph['video_tracks']
    (original,) = track['clips']
    track['clips'] = [
        dict(original, id='before', timeline_out_ms=2000, source_out_ms=2000),
        dict(original, id='after', timeline_in_ms=2000, timeline_out_ms=4000, source_in_ms=3000),
    ]
    graph.update(
        duration_ms=4000,
        audio_mix=[],
        audio_tracks=[],
        clip_transitions=[
            dict(
                id='seam',
                media='video',
                track_id=track['id'],
                edge='seam',
                left_clip_id='before',
                right_clip_id='after',
                duration_ms=500,
                start_ms=1750,
                end_ms=2250,
                look={'id': 'impact_glitch'},
            )
        ],
    )
    with_transition = tmp_path / 'seam.mp4'
    seam = RenderJob(
        str(sealed),
        '',
        str(with_transition),
        settings,
        0,
        4,
        video_graph=graph,
        export_context={'decode_backend': 'software'},
    )
    from twobyteasr.exports import export_run_log

    events = []
    note = export_run_log.note_export

    def trace(k, v):
        if k.startswith('smart_') or k == 'segment_format_difference':
            events.append((k, v))
        note(k, v)

    monkeypatch.setattr(export_run_log, 'note_export', trace)
    run_render_job(tool, seam)
    edited = packets(with_transition)
    assert len(edited) == 240
    assert all(edited[i] == old[i] and edited[i + 180] == old[i + 240] for i in range(60)), events
    assert ('smart_gop_selection', {'copied_frames': 120, 'encoded_frames': 120}) in events
    # The middle two GOPs contain the real 30-frame transition. Compare all
    # their decoded pictures to a separate serial render without a receipt.
    import numpy as np

    def luma(path):
        with av.open(str(path)) as mux:
            return [frame.to_ndarray(format='yuv420p')[:180].astype(np.int16) for frame in mux.decode(video=0)]

    reference = tmp_path / 'serial.mp4'
    with monkeypatch.context() as scope:
        scope.setattr(smart, '_receipts', smart.OrderedDict())
        run_render_job(
            tool,
            replace(
                seam,
                output_path=str(reference),
                completion_metadata={},
                export_context={'decode_backend': 'software', 'parallel_segments': 1},
            ),
        )
    actual, expected = luma(with_transition), luma(reference)
    assert len(actual) == len(expected) == 240
    for i in range(60, 180):
        errors = [np.abs(actual[i] - expected[j]).mean() for j in (i - 1, i, i + 1)]
        assert errors[1] < min(errors[0], errors[2]), (i, errors)
    sealed.write_bytes(sealed.read_bytes() + b'changed')
    assert (
        smart.attempt(tool, replace(job, completion_metadata={}, output_path=str(tmp_path / 'reject.mp4'))) is None
    )
