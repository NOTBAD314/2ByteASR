"""A physically truncated input can still supply an intact edit; never pad its missing data."""
import hashlib
from dataclasses import replace
from pathlib import Path

import av
import pytest
from PySide6.QtWidgets import QApplication

from .test_export_fast_validation import media
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia


@pytest.mark.parametrize('route', ['direct','blend','crop'])
@pytest.mark.parametrize('region', ['front','missing','crosses','edited'])
def test_real_cut_recording_checks_only_used_ranges(media, tmp_path, monkeypatch, route, region):
    app=QApplication.instance() or QApplication([])
    ffmpeg, source=media
    project=SubtitleProject(media=StudioMedia(str(source),duration_ms=8000,width=160,height=90))
    project.validate()
    graph=capture_video_graph(project)
    clip=graph['video_tracks'][0]['clips'][0]
    if route=='crop':
        clip['effects']={'crop':dict(left=0,right=.01,top=0,bottom=0)}
    elif route=='blend':
        clip['effects']={'blendMode':'lighten'}
    if region=='edited':
        clip.update(timeline_in_ms=0,timeline_out_ms=1000,source_in_ms=1500,source_out_ms=2500)
        for layer in graph['audio_mix']:
            layer.update(timeline_in_ms=0,timeline_out_ms=1000,source_in_ms=1500,source_out_ms=2500)
        graph['duration_ms']=1000
    original=source.read_bytes()
    output=tmp_path/'export.mp4'
    start={'front':1.,'missing':6.,'crosses':3.3,'edited':0.}[region]
    job=RenderJob(str(source),'',str(output),
        RenderSettings(encoder='libx264',preset='ultrafast',fps=30,width=160,height=90),
        start_seconds=start,duration_seconds=1.,video_graph=graph)
    def decoded(path):
        with av.open(str(path)) as mux:
            frames = [hashlib.sha256(f.to_ndarray(format='rgb24').tobytes()).digest() for f in mux.decode(video=0)]
        with av.open(str(path)) as mux:
            audio = b''.join(f.to_ndarray().tobytes() for f in mux.decode(audio=0))
        return frames, audio
    if region in ('front','edited'):
        reference = tmp_path/'intact.mp4'
        run_render_job(ffmpeg,replace(job,output_path=str(reference),completion_metadata={},export_context={}))
        expected = decoded(reference)
        assert len(expected[0]) == 30 and len(expected[1]) >= 47000*2
    source.write_bytes(original[:len(original)//2])
    if region in ('missing','crosses'):
        with pytest.raises(RuntimeError):
            run_render_job(ffmpeg,job)
        assert not output.exists()
    else:
        run_render_job(ffmpeg,job)
        assert decoded(output) == expected


def test_b_frames_and_audio_are_checked_by_presentation_time(media):
    from fractions import Fraction
    from twobyteasr.exports.mp4_source_ranges import truncated_recording
    _,src=media
    binary=src.read_bytes()
    cut=len(binary)//2
    with av.open(str(src)) as mux:
        packets=[(p.pts*mux.streams.video[0].time_base,p.dts*mux.streams.video[0].time_base,
                  p.pos+p.size<=cut) for p in mux.demux(video=0) if p.dts is not None]
    missing_pts=min(pts for pts,dts,ok in packets if not ok)
    last_decode=max(pts for pts,dts,ok in packets if ok)
    # Use this recording's real reorder pattern. There is a complete future reference
    # after the first missing B picture; both the index bytes and the sampled PTS matter.
    assert last_decode>missing_pts
    src.write_bytes(binary[:cut])
    tick=Fraction(1,30)
    before=missing_pts-tick
    for value, expected in ((before,False),(missing_pts,True),(last_decode,False)):
        assert truncated_recording(src,{('video',0):[(value,value,tick)]}) is expected
    assert not truncated_recording(src,{('video',0):[(before,last_decode,last_decode-before)]})
    # The audio at the later time is gone even though that particular video frame exists.
    assert truncated_recording(src,{('audio',0):[(last_decode,last_decode+tick,None)]})
    assert not truncated_recording(src,{('audio',0):[(0,Fraction(1),None)]})
