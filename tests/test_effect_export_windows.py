from fractions import Fraction
from dataclasses import replace
import shutil
import subprocess

import av
import numpy as np
import pytest

from twobyteasr.exports.effect_range import reduce_clip
from twobyteasr.exports.studio_render import RenderJob, RenderSettings, build_render_command
from twobyteasr.timeline.object_masks import Key, ObjectMask, Shape
from .test_w2e_object_mask_and_tracking import movie


def test_crop_preserves_outer_interpolation_neighbours_and_removes_cutout():
    clip = dict(timeline_in_ms=4000,timeline_out_ms=6000,source_in_ms=800,source_out_ms=4800,playback_rate=2,
                transform={},effects={'object_masks':[dict(start_ms=800,end_ms=1800)],
                'fxStack':[dict(start_ms=2000,end_ms=2200),dict(start_ms=500,end_ms=1100)],
                'video_keyframes':{'position_x':[[400,.2,'linear'],[1000,.6,'linear']],
                                   'opacity':[[1000,0,'ease-in'],[3800,1,'linear']]}})
    assert reduce_clip(clip,clip,4500,5000)
    assert clip['transform']=={'position_x':.6}
    assert list(clip['effects']['video_keyframes'])==['opacity']
    assert 'object_masks' not in clip['effects']
    assert clip['effects']['fxStack']==[dict(start_ms=2000,end_ms=2200)]
    clip['effects']={'object_masks':[dict(use='cutout',start_ms=0,end_ms=1800)]}
    assert not reduce_clip(clip,clip,4500,5000)


@pytest.mark.parametrize('mode',['motion','scale','rect','ellipse'])
def test_native_ffmpeg_pixels_match_studio_samples(movie, tmp_path, mode):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage,QPainter
    from twobyteasr.exports.video_export import paint_layer
    from twobyteasr.studio.object_mask_ui import _picture
    from twobyteasr.studio.video_keyframe_editor import sampled_transform
    from twobyteasr.exports.timeline_media import TIME_CONTRACT
    from twobyteasr.system.platform_media import ffmpeg_tool
    ffmpeg = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('requires FFmpeg')
    masks = []
    if mode in ('motion','scale'):
        curves = {k:[[100,v,'ease-in-out'],[700,w,'linear']] for k,v,w in
                  [('position_x',.4,.6),('position_y',.45,.55),('scale_x',.6,.9),
                   ('scale_y',.6,1.),('rotation',-15,20),('opacity',.35,.85)]}
        if mode=='scale':
            curves.pop('rotation')
        effects = {'video_keyframes':curves}
    else:
        for i,use in enumerate(('cover','replace','grade','mosaic')):
            a = 100+200*i
            shape = Shape.box(mode,(.1,.15,.65,.8))
            mask = ObjectMask.new(a,shape,a+200)
            masks.append(replace(mask, use=use,replacement_color='#e60044',
                         keys=(Key(a,shape,ease='ease-out'),Key(a+150,Shape.box(mode,(.25,.2,.8,.9))))))
        effects={'object_masks':[m.to_dict() for m in masks]}
    clip = dict(id='c',asset_id='a',source_in_ms=0,timeline_in_ms=0,source_out_ms=900,timeline_out_ms=900,
                effects=effects,transform={'anchor_x':.3} if mode=='motion' else {},enabled=True,playback_rate=1.)
    graph = dict(media_time_contract=TIME_CONTRACT,width=144,height=88,duration_ms=900,fps=10,audio_mix=[],
                 media_pool=[dict(asset_id='a',canonical_source=str(movie),video_metadata=dict(width=144,height=88))],
                 video_tracks=[dict(id='v',clips=[clip])])
    job=RenderJob(str(movie),'',str(tmp_path/'native.mp4'),
                  RenderSettings(encoder='libx264',preset='ultrafast',quality=0,fps=10,audio_codec='none'),
                  direct_video_graph=graph,start_seconds=.1,duration_seconds=.8)
    subprocess.run(build_render_command(ffmpeg,job),check=True,capture_output=True,timeout=12)
    with av.open(job.output_path) as mux:
        actual=[f.to_ndarray(format='rgb24') for f in mux.decode(video=0)]
    assert len(actual)==8
    with av.open(str(movie)) as mux:
        source=[f.to_ndarray(format='rgba') for f in mux.decode(video=0)]
    for i,frame in enumerate(actual,1):
        src=QImage(source[i].data,144,88,144*4,QImage.Format_RGBA8888)
        image=_picture(src,masks,i*100)
        expected=QImage(144,88,QImage.Format_RGBA8888)
        expected.fill(Qt.black)
        with QPainter(expected) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            layer=dict(clip,transform=sampled_transform(clip['transform'],effects,i*100))
            paint_layer(painter,144,88,image,layer)
        pixels=np.frombuffer(expected.constBits(),np.uint8).reshape(88,144,4)[:,:,:3]
        diff=np.abs(frame.astype(float)-pixels)
        assert diff.mean()<6,(i,diff.mean())
        # Flat interiors are insensitive to differences in chroma subsampling.
        for y,x in ((12,14),(38,45),(62,100)):
            area=pixels[y-2:y+3,x-2:x+3]
            if area.astype(float).std(axis=(0,1)).max()<2:
                assert diff[y,x].max()<18,(i,y,x,frame[y,x],pixels[y,x])

def test_disjoint_bitmap_and_pen_windows_skip_every_clean_frame(movie,tmp_path,monkeypatch):
    from twobyteasr.exports import effect_frames
    from twobyteasr.exports.studio_render import run_render_job
    from twobyteasr.exports.timeline_media import TIME_CONTRACT, export_range_graph
    from twobyteasr.exports.export_filtergraph import compile_video_filtergraph
    from twobyteasr.system.platform_media import ffmpeg_tool
    ffmpeg = ffmpeg_tool() if ffmpeg_tool().is_file() else shutil.which('ffmpeg')
    if not ffmpeg:
        pytest.skip('requires FFmpeg')
    plane=np.zeros((88,144),np.uint8)
    plane[10:60,18:90]=255
    pen=Shape.pen([(0,0,0,0,0,0),(1,0,1,0,1,0),(.5,1,.5,1,.5,1)])
    masks=[replace(ObjectMask.new(a,shape,b),use='replace',replacement_color='#ff0000')
           for a,b,shape in [(200,300,Shape.bitmap(plane)),(600,800,pen)]]
    effects={'object_masks':[m.to_dict() for m in masks],
             'video_keyframes':{'opacity':[[700,1,'ease-in'],[850,.8,'linear']]}}
    clip=dict(id='c',asset_id='a',source_in_ms=0,timeline_in_ms=0,source_out_ms=900,timeline_out_ms=900,
              effects=effects,transform={},enabled=True,playback_rate=1.)
    graph=dict(media_time_contract=TIME_CONTRACT,width=144,height=88,duration_ms=900,fps=10,audio_mix=[],
               media_pool=[dict(asset_id='a',canonical_source=str(movie),video_metadata=dict(width=144,height=88))],
               video_tracks=[dict(id='v',clips=[clip])])
    settings=RenderSettings(encoder='libx264',preset='ultrafast',quality=0,fps=10,audio_codec='none')
    job=RenderJob(str(movie),'',str(tmp_path/'split.mp4'),settings,video_graph=graph,
                  start_seconds=.1,duration_seconds=.7)
    visited=[]
    paint=effect_frames.keyed_frames
    def observed(plan,graph,shield,cancelled,indices):
        visited.extend(indices)
        yield from paint(plan,graph,shield,cancelled,indices)
    monkeypatch.setattr(effect_frames,'keyed_frames',observed)
    run_render_job(ffmpeg,job)
    assert visited==[1,5,6]
    with av.open(job.output_path) as mux:
        pixels=[f.to_ndarray(format='rgb24')[25,60].astype(int) for f in mux.decode(video=0)]
    assert [i for i,p in enumerate(pixels) if p[0]>235 and max(p[1:])<16]==visited
    reduced=export_range_graph(graph,0,.2)
    plain=export_range_graph(graph,0,.2)
    plain['video_tracks'][0]['clips'][0].update(effects={},transform={})
    clean=replace(job,video_graph=None,start_seconds=0,duration_seconds=.2,direct_video_graph=reduced)
    assert compile_video_filtergraph(ffmpeg,clean,'null')==compile_video_filtergraph(
        ffmpeg,replace(clean,direct_video_graph=plain),'null')
    assert clip['effects']==effects

def test_styled_alpha_caches_only_the_local_silhouette():
    from twobyteasr.timeline.object_masks import raster, style_alpha
    shape=Shape.pen([(.40,.4,.40,.4,.41,.38),(.6,.48,.6,.45,.6,.5),(.48,.55,.45,.55,.48,.55)])
    mask=replace(ObjectMask.new(10,shape,900),feather=3,expand=2,invert=True)
    size=(640,360)
    bounds,tile,outside=mask.region_alpha(20,size)
    assert outside==255 and tile is mask.region_alpha(30,size)[1]
    assert tile.size < size[0]*size[1]//6
    reference=style_alpha(raster(shape,size),3,2,True)
    np.testing.assert_array_equal(mask.alpha(20,size),reference)
