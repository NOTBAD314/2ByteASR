"""Negative controls for the continuous take and retained source identity."""
from copy import deepcopy
from pathlib import Path

import av
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QUndoStack

from tests.test_continuous_take import make_test_movie
from twobyteasr.playback.continuous_media import identity, render_continuous
from twobyteasr.projects.studio_project import (
    MediaAsset, StudioCue, StudioMedia, SubtitleProject, load_project, save_project, sync_linked_av_contract,
)
from twobyteasr.timeline.clip_speed import clip_timing_command
from twobyteasr.timeline.continuous_clock import ContinuousClock
from twobyteasr.timeline.continuous_edit import NeedMedia, Prepared
from twobyteasr.timeline.studio_edit_sequence import sequence_of


def make(folder, *, count=1):
    QApplication.instance() or QApplication([])
    src = folder/'recording.mov'
    make_test_movie(src, channels=(2,)*count)
    p = SubtitleProject(StudioMedia(str(src),src.name,2000,'clock',width=64,height=36),
                        cues=[StudioCue('line',500,1500,'中段')])
    p.validate()
    p.media_pool[0].video_metadata.update(has_video=True, width=64, height=36, fps=25)
    streams = [dict(ordinal=i,index=i+1,channels=2,sample_rate=48000,default=i==0) for i in range(count)]
    p.media_pool[0].audio_metadata.update(has_audio=True, sample_rate=48000, channels=2, streams=streams)
    sync_linked_av_contract(p)
    return load_project(save_project(p, folder/'original.2byteproj'))


def options(p, *, follow=True):
    target = p.video_tracks[0]
    return dict(selections=[(target.id, target.clips[0].id)],continuous_curve=(.5,1.5,'linear'),
                follow_captions=follow)


def prepare(p, folder, *, follow=True):
    with pytest.raises(NeedMedia) as req:
        clip_timing_command(p, **options(p,follow=follow))
    take = req.value.take
    dst = folder/'clip.mov'
    result = render_continuous(take.source,dst,0,take.clock)
    return Prepared(take,str(dst),identity(dst),'timeline',dict(has_video=True,width=64,height=36,fps=25),
                    deepcopy(p.media_pool[0].audio_metadata),result)


def test_normally_missing_asset_cannot_be_silently_restored_to_a_different_take(tmp_path):
    p=make(tmp_path)
    destination = tmp_path/'recording-curve.mov'
    p.media_pool.append(MediaAsset('reserved',str(destination),'old',offline=True))
    with pytest.raises(NeedMedia) as req:
        clip_timing_command(p,**options(p))
    with pytest.raises(ValueError,match='离线'):
        req.value.take.check_destination(tmp_path/'missing'/ '..'/destination.name)
    assert not destination.exists() and p.media_pool[-1].offline


@pytest.mark.parametrize('deleted', [False,True])
def test_user_stream_ownership_and_gain_survive_reopen(tmp_path, deleted):
    p=make(tmp_path,count=2)
    follow=next(t for t in p.audio_tracks if t.stream_ordinal==1)
    assert p.media_pool[0].audio_metadata['stream_lanes_for']==['V1']
    if deleted:
        p.audio_tracks.remove(follow)
        sync_linked_av_contract(p)
    else:
        follow.muted=True
        follow.clips[0].gain_db=-8.
    take=prepare(p,tmp_path)
    take.audio.pop('stream_lanes_for',None)
    clip_timing_command(p,prepared=take,**options(p)).redo()
    restored=load_project(save_project(p,tmp_path/'restored.2byteproj'))
    lanes=[t for t in restored.audio_tracks if t.stream_ordinal==1]
    assert len(lanes)==int(not deleted)
    if lanes:
        assert lanes[0].muted and lanes[0].clips[0].gain_db==-8.
        assert lanes[0].clips[0].asset_id==restored.video_tracks[0].clips[0].asset_id


@pytest.mark.parametrize('follow',[True,False])
def test_legacy_caption_projection_is_a_draft_and_never_a_change_to_the_source(tmp_path, follow):
    p=make(tmp_path)
    p.render_settings.pop('_cue_domain',None)
    p.studio_state.pop('caption_timeline',None)
    p.generation_metadata['translations']={'line':'reviewed'}
    original=deepcopy(p.generation_metadata)
    original_id=p.media_pool[0].asset_id
    ready=prepare(p,tmp_path,follow=follow)
    assert p.generation_metadata==original and len(p.media_pool)==1
    stack=QUndoStack()
    stack.push(clip_timing_command(p,prepared=ready,**options(p,follow=follow)))
    assert p.render_settings.get('_cue_domain')=='timeline'
    assert len(p.cues)==1 and p.cues[0].text=='中段'
    assert p.cues[0].start_ms==(round(ready.take.clock.project(500)) if follow else 500)
    assert not sequence_of(p).is_linear_source() and not sequence_of(p).is_identity()
    p.media_pool[0].video_metadata['probe-result']=87
    stack.undo()
    assert p.generation_metadata==original
    assert sequence_of(p).is_identity() and p.media_pool[0].asset_id==original_id
    assert p.media_pool[0].video_metadata['probe-result']==87
    stack.redo()
    assert p.media_pool[0].video_metadata['probe-result']==87
    reopened=load_project(save_project(p,tmp_path/'reopened.2byteproj'))
    assert not sequence_of(reopened).is_identity() and not sequence_of(reopened).is_linear_source()
    assert len(reopened.cues)==1
    stack.undo()
    Path(ready.path).write_bytes(b'wrong source')
    stack.redo()
    assert p.media_pool[-1].offline and p.media_pool[-1].relink_state=='offline'


def test_reject_a_time_gap_before_it_can_pull_future_sound_into_the_cut(tmp_path):
    from fractions import Fraction
    path=tmp_path/'gap.mkv'
    with av.open(str(path),'w',format='matroska') as out:
        v=out.add_stream('ffv1',rate=25)
        v.width,v.height,v.pix_fmt=64,36,'yuv420p'
        a=out.add_stream('pcm_s16le',rate=48000)
        a.layout='stereo'
        for i in range(68):
            frame=av.VideoFrame.from_ndarray(np.zeros((36,64,3),'u1'),format='rgb24')
            frame.pts,frame.time_base=i,Fraction(1,25)
            for packet in v.encode(frame):
                out.mux(packet)
            if i in (12,13,14):
                continue
            af=av.AudioFrame.from_ndarray(np.full((1,3840),123,'i2'),format='s16',layout='stereo')
            af.sample_rate,af.time_base,af.pts=48000,Fraction(1,48000),i*1920
            for packet in a.encode(af):
                out.mux(packet)
        for stream in (v,a):
            for packet in stream.encode():
                out.mux(packet)
    output=tmp_path/'take.mov'
    with pytest.raises(ValueError,match='时间戳不连续'):
        render_continuous(path,output,0,ContinuousClock(2000,.5,2,'smooth'))
    assert not output.exists()
