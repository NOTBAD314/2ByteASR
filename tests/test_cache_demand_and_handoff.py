import json
from pathlib import Path
from types import SimpleNamespace as S
from copy import deepcopy
from threading import Event
import pytest

from twobyteasr.playback.render_cache_demand import Observations,estimated_cost,needed
from twobyteasr.playback.render_cache_handoff import aligned,FrameHandoff
from twobyteasr.studio.studio_prerender import detached_record
from twobyteasr.exports import render_cache_worker as worker
from twobyteasr.exports.render_cache_codec import CANDIDATES
from .test_render_chunks import fixture


def test_intervals_respect_real_time_samples_and_keep_red_after_a_later_fast_frame():
    rows=[[{'effects':{'layer3d':{'enabled':True},'fxStack':[{'id':'grain'}]}},[]]]
    assert estimated_cost(rows,{('grain',):10})>16.7
    assert not needed(60,60,23,{59,120},{61,63,66})
    assert needed(60,60,1,{119},{61,62,63})
    o=Observations()
    w=S(live=S(quality_losses=1),samples=[
        dict(project_ms=1000,composition_ms=22,compose_end=1),
        dict(project_ms=1100,composition_ms=50,compose_end=2,render_chunk='used'),
        dict(project_ms=1200,space_scale=.7,compose_end=3)])
    assert o.collect(w,60)
    assert o.sets()==({60,72},set()) and not o.collect(w,60)
    o.invalidate(60,11)
    assert o.sets()==({72},set())


def test_automatic_skips_light_chunks_and_manual_prepares_them(tmp_path,monkeypatch):
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_project,'studio_data_root',lambda:tmp_path/'studio')
    monkeypatch.setattr(worker,'select',lambda *_:CANDIDATES[-1])
    doc=dict(graph=fixture(tmp_path),range=(0,400),position=0)
    results=[]
    worker.run(dict(deepcopy(doc),automatic=True),results.append,lambda:False)
    assert any('estimate' in r for r in results)
    assert not any(r.get('path') for r in results)
    results.clear()
    worker.run(dict(deepcopy(doc),automatic=False),results.append,lambda:False)
    assert any(r.get('path') for r in results)
    assert not any(r.get('error') for r in results)


def test_candidate_is_not_shown_until_its_own_frame_covers_this_generation():
    layer=dict(clip_id='cache-1',source_path='clip.preview.mkv',source_ms=1010)
    f=S(pts_ms=1000,frame_end_ms=1017,path='clip.preview.mkv',epoch=3,generation=4)
    runtime=S(last_frame=f,_epoch=3,generation=4,_seek_token=5,frame_age_ms=2,
              prepare=lambda *a:None,set_preview_size=lambda *a:None,request_frame=lambda *a,**k:None)
    scene=S(_warm_ids=set(),_layers=[],_player_for=lambda *a:runtime,width=lambda:640,height=lambda:360,_preview_scale=1)
    h=FrameHandoff()
    assert h.stage(scene,layer,5,True,1,60) is None
    assert h.stage(scene,layer,5,False,1,60) is None  # paused still is not a running decoder
    f=runtime.last_frame=deepcopy(f)
    assert h.stage(scene,layer,5,False,1,60) is layer
    assert h.stage(scene,layer,6,False,1,60) is None
    assert not aligned(f,runtime,dict(layer,source_ms=1017),5,60)
    assert not aligned(f,runtime,dict(layer,source_ms=999),5,60)
    f.epoch=2
    assert h.stage(scene,layer,5,False,1,60) is None


def test_mask_snapshot_yields_and_detaches_nested_mutable_values():
    src={'effects':{'object_masks':[{'samples':list(range(2500))}]}}
    g=detached_record(src);steps=0
    while True:
        try:next(g);steps+=1
        except StopIteration as done:break
    # StopIteration variable is cleared after its exception block.
    from dataclasses import dataclass
    @dataclass
    class Clip:effects:dict
    def collect():
        return (yield from detached_record(Clip(src)))
    it=collect()
    while True:
        try:next(it)
        except StopIteration as result:
            value=result.value;break
    assert steps>=9 and value=={'effects':src}
    src['effects']['object_masks'][0]['samples'].clear()
    assert len(value['effects']['effects']['object_masks'][0]['samples'])==2500


def test_repeated_source_read_reuses_only_the_matching_input_pts(tmp_path):
    from fractions import Fraction
    from twobyteasr.exports.effect_stream import WindowDecoder
    fixture(tmp_path);path=str(tmp_path/'source.mkv')
    def stopped():return False
    stopped.shared_source_picture=[]
    left,right,ref=[WindowDecoder(path,cb) for cb in (stopped,stopped,None)]
    try:
        for index,(a,b) in enumerate(((0,0),(1,1),(2,3),(4,4))):
            def grab(dec,frame):return dec.read(Fraction(frame,30),context={'timeline_frame_index':index})
            x,_=grab(left,a)
            y,receipt=grab(right,b)
            target,_=grab(ref,b)
            assert bytes(y[2])==bytes(target[2])
            assert not receipt['exclusive_bgra']
            if a==b:assert x is y
    finally:
        for d in (left,right,ref):d.close()


def test_start_on_original_preserves_exact_seek_and_audio_ownership():
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin as Flow
    video=S(_clock_only=False,_media_attached=True,_seek_hold_active=False,
            playback_position_snapshot=lambda:S(exact_seek_pending=False))
    scene=S(_base_layer={'primary_media':True})
    p=S(video=video,video_compositor=scene,_playback_mode='source',audio_engine=S(ready_for_playback=lambda:True))
    p._settled_original_picture=lambda:Flow._settled_original_picture(p)
    p._playback_buffers_ready=lambda **kw:Flow._playback_buffers_ready(p,**kw)
    assert Flow._original_can_start(p)
    video._seek_hold_active=True
    assert not Flow._original_can_start(p)
    video._seek_hold_active=False;p.audio_engine.ready_for_playback=lambda:False
    assert not Flow._original_can_start(p)
    p.audio_engine.ready_for_playback=lambda:True;p._caption_seek_preparation=S(pending=object())
    assert not Flow._original_can_start(p)


def test_rendered_light_and_heavy_rows_have_distinct_visible_colours():
    from PySide6.QtGui import QImage,QPainter
    from twobyteasr.studio.studio_prerender import WorkArea
    p=object();timeline=S(project=p,TRACK_HEADER_WIDTH=0,width=lambda:200,
                          _x_to_time=lambda x:x*10,_time_to_x=lambda ms:ms/10)
    area=S(project=p,starts=[0,60],fps=60,slow=set(),blocked_at=None,rows={
        0:dict(frames=60,path='ready',wanted=False),60:dict(frames=60,path='ready',wanted=True)})
    image=QImage(200,20,QImage.Format_RGB32);image.fill(0)
    painter=QPainter(image);WorkArea.paint_bar(area,painter,timeline);painter.end()
    assert image.pixelColor(30,2).name()=='#7396b3'
    assert image.pixelColor(140,2).name()=='#53bf85'


def test_manual_and_shifted_ranges_reuse_complete_interior_chunks(tmp_path):
    from twobyteasr.exports.render_chunks import chunks
    graph=fixture(tmp_path)
    track=graph['video_tracks'][0];clip=track['clips'][0]
    clip.update(timeline_out_ms=5000,source_out_ms=5000)
    track['clips']=[clip];graph['fps']='60'
    manual=list(chunks(graph,0,4000,'same-engine'))
    auto=list(chunks(graph,370,3300,'same-engine'))
    keys={c.first:c.key for c in manual}
    assert auto[0].first==23
    assert [c.first for c in auto[1:-1]]==[60,120]
    assert all(c.key==keys[c.first] for c in auto[1:-1])
