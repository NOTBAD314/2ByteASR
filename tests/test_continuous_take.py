"""A continuous take owns real timestamps. No change to the existing project schema."""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
from threading import Event
from pathlib import Path

import av
import numpy as np
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.continuous_media import Cancelled, identity, render_continuous
from twobyteasr.projects.studio_project import (
    StudioCue, StudioMedia, SubtitleProject, load_project, save_project,
)
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.continuous_clock import ContinuousClock
from twobyteasr.timeline.continuous_edit import NeedMedia, Prepared
from twobyteasr.timeline.studio_clip_edit import clip_edit_command


def make_test_movie(path, *, channels=(2,), sr=48000):
    with av.open(str(path), 'w', format='mov') as out:
        video = out.add_stream('png', rate=25)
        video.width, video.height, video.pix_fmt = 64, 36, 'rgb24'
        audio = []
        for width in channels:
            stream = out.add_stream('pcm_s16le', rate=sr)
            stream.layout = 'stereo' if width == 2 else 'mono'
            audio.append(stream)
        for n in range(50):
            f = av.VideoFrame.from_ndarray(np.full((36, 64, 3), 3*n, 'u1'), format='rgb24')
            f.pts, f.time_base = n, Fraction(1,25)
            for item in video.encode(f):
                out.mux(item)
            t = np.arange(n*sr//25, (n+1)*sr//25)/sr
            for j, stream in enumerate(audio):
                x = (6000*np.sin(t*2*np.pi*(440+j*161))).astype('<i2')
                a = av.AudioFrame.from_ndarray(np.repeat(x,channels[j]).reshape(1,-1),
                                               format='s16', layout=stream.layout.name)
                a.sample_rate, a.pts, a.time_base = sr, n*sr//25, Fraction(1,sr)
                for item in stream.encode(a):
                    out.mux(item)
        for item in video.encode():
            out.mux(item)
        for stream in audio:
            for item in stream.encode():
                out.mux(item)


@pytest.mark.parametrize('shape', ['linear', 'smooth'])
@pytest.mark.parametrize('sr', [44100, 48000])
def test_real_movie_owns_uneven_sample_intervals(tmp_path, shape, sr):
    src, dst = tmp_path/'source.mov', tmp_path/'result.mov'
    make_test_movie(src, channels=(1,2), sr=sr)
    original = src.read_bytes()
    clock = ContinuousClock(1733, '.5', '2', shape)
    result = render_continuous(src, dst, 137, clock)
    assert src.read_bytes() == original
    assert len(result['audio']) == 2
    with av.open(str(dst)) as out:
        frames = [((f.pts * f.time_base)*1000, int(f.to_ndarray(format='rgb24')[0,0,0])) for f in out.decode(video=0)]
    assert frames[0] == (0, 9)
    for i, (t, value) in enumerate(frames):
        assert value == 3*(3+i)
        assert abs(max(0, (3+i)*40-137)-clock.source(t)) < Fraction(1, 400)
    assert frames[-1][1] == 3*46
    for i, width in enumerate((1,2)):
        with av.open(str(dst)) as out:
            audio = np.concatenate([frame.to_ndarray().reshape(-1,width) for frame in out.decode(audio=i)])
        assert len(audio) == round(clock.duration*sr/1000)
        tone = audio[:,0]
        peak = np.argmax(abs(np.fft.rfft(tone*np.hanning(len(tone)), 131072)))
        assert abs(peak*sr/131072-440-i*161) < 1.


def test_cancel_races_and_existing_media_are_safe(tmp_path):
    src, dst = tmp_path/'source.mov', tmp_path/'result.mov'
    make_test_movie(src)
    clock = ContinuousClock(2000, .5, 2, 'smooth')
    stopped = Event()
    with pytest.raises(Cancelled):
        render_continuous(src,dst,0,clock,stop=stopped,progress=lambda value:stopped.set())
    assert not dst.exists() and not list(tmp_path.glob('*.partial.mov'))
    dst.write_bytes(b'keep')
    with pytest.raises(ValueError):
        render_continuous(src,dst,0,clock)
    assert dst.read_bytes() == b'keep'
    with pytest.raises(ValueError):
        render_continuous(src,src,0,clock)


@pytest.mark.parametrize('speeds', [(.5, 1.5), (.5, 2.)])
def test_same_duration_curve_is_a_real_edit_and_undoable(tmp_path, speeds):
    app = QApplication.instance() or QApplication([])
    src, dst = tmp_path/'source.mov', tmp_path/'take.mov'
    make_test_movie(src)
    p = SubtitleProject(StudioMedia(str(src),src.name,2000,'clock',width=64,height=36),
                        cues=[StudioCue('line',500,1500,'中段')])
    p.validate()
    p.media_pool[0].video_metadata.update(has_video=True, width=64, height=36, fps=25)
    p.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=48000, channels=2)
    p = load_project(save_project(p, tmp_path/'original.2byteproj'))
    stack = QUndoStack()
    original = deepcopy(p.video_tracks), deepcopy(p.audio_tracks), deepcopy(p.media_pool)
    clip = p.video_tracks[0].clips[0]
    target = [(p.video_tracks[0].id, clip.id)]
    args = dict(continuous_curve=(*speeds,'smooth'))
    with pytest.raises(NeedMedia) as request:
        clip_timing_command(p, target, **args)
    assert (p.video_tracks,p.audio_tracks,p.media_pool) == original
    take = request.value.take
    made = render_continuous(src,dst,0,take.clock)
    ready = Prepared(take,str(dst),identity(dst),'new-take',dict(has_video=True,width=64,height=36,fps=25),
                     dict(has_audio=True,sample_rate=48000,channels=2),made)
    command = clip_timing_command(p,target,prepared=ready,**args)
    assert (p.video_tracks,p.audio_tracks,p.media_pool) == original
    stack.push(command)
    assert len(p.media_pool)==2 and p.media_pool[0].canonical_source == str(src)
    assert p.video_tracks[0].clips[0].asset_id == p.media_pool[1].asset_id
    assert p.audio_tracks[0].clips[0].asset_id == p.media_pool[1].asset_id
    assert p.video_tracks[0].clips[0].playback_rate == p.audio_tracks[0].clips[0].playback_rate == 1.
    assert p.video_tracks[0].clips[0].timeline_out_ms == take.clock.duration
    assert (p.cues[0].start_ms, p.cues[0].end_ms) == tuple(round(take.clock.project(t)) for t in [500,1500])
    stack.undo()
    assert (p.video_tracks,p.audio_tracks,p.media_pool) == original
    assert (p.cues[0].start_ms,p.cues[0].end_ms)==(500,1500)
    stack.redo()
    reopened = load_project(save_project(p,tmp_path/'copy.2byteproj'))
    assert len(reopened.media_pool)==2
    assert reopened.media_pool[-1].video_metadata['continuous_retime']['video_sha256'] == made['video']
    assert reopened.video_tracks[0].clips[0].asset_id==reopened.audio_tracks[0].clips[0].asset_id
    clip_edit_command(reopened, target[0][0], 'split', clip_id=clip.id,time_ms=667).redo()
    assert [v.source_in_ms for v in reopened.video_tracks[0].clips]==[0,667]
    assert [v.source_in_ms for v in reopened.audio_tracks[0].clips]==[0,667]
    from twobyteasr.timeline.continuous_clock import recorded_window
    window = recorded_window(reopened.media_pool[-1],667,take.clock.duration)
    assert window.source(0)==take.clock.source(667)
    assert abs(window.inverse(take.clock.source(777)).point()-110) < Fraction(1,10**8)
    assert recorded_window(reopened.media_pool[-1],-1,100) is None
    stack.undo()
    dst.write_bytes(b'changed independently')
    with pytest.raises(ValueError,match='已变化'):
        clip_timing_command(p,target,prepared=ready,**args)
    assert (p.video_tracks,p.audio_tracks,p.media_pool)==original
