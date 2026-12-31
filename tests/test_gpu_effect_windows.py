from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.exports.export_filtergraph import _DEFAULTS
from twobyteasr.exports.gpu_geometry import affine
from twobyteasr.exports.gpu_effect_shader import Tiles, clean_runs, shader
from twobyteasr.exports.gpu_mask_samples import sample_mask, blur_weights
from twobyteasr.exports.native_frame_windows import NativeRouteUnavailable
from twobyteasr.timeline.object_masks import ObjectMask, Shape, Key
from twobyteasr.timeline.video_keyframes import sampled_transform


def scene(masks=(), curves=None, modifiers=None):
    return dict(width=320,height=180,transform=dict(_DEFAULTS),masks=[m.to_dict() for m in masks],
                effects=dict(video_keyframes=curves or {},video_keyframe_modifiers=modifiers or {}))


@pytest.mark.parametrize('angle',[0,22,-28,90,179])
def test_inverse_table_matches_qt_pixel_centers(angle):
    from PySide6.QtCore import QPointF
    from twobyteasr.playback.video_compositor import layer_geometry
    pose=dict(_DEFAULTS,rotation=angle,position_x=.3,position_y=.62,anchor_x=.1,anchor_y=.69,scale_x=.74,scale_y=1.27)
    rect,forward=layer_geometry(1920,1080,dict(transform=pose),1920,1080)
    inverse,ok=forward.inverted()
    assert ok
    mat=np.asarray(affine(pose,1920,1080))[:,:3]
    for x,y in [(0,0),(1919,1079),(300,600),(931,251)]:
        point=inverse.map(QPointF(x+.5,y+.5))
        expected=(point.x()-rect.left())/rect.width(),(point.y()-rect.top())/rect.height()
        np.testing.assert_allclose(mat@[(x+.5)/1920,(y+.5)/1080,1],expected,atol=1e-7)


def test_physics_and_bezier_at_nonzero_worker_in_match_the_full_curve():
    from twobyteasr.exports.effect_range import reduce_clip
    curve=[[0,.5,'bezier:0.4,0,0.8,0.5'],[950,.75,'hold'],[3000,.75,'linear']]
    s=scene(curves={'position_x':curve},modifiers={'position':{'kind':'bounce'}})
    clip=dict(effects=dict(s['effects']),transform={},source_in_ms=0,timeline_in_ms=0,timeline_out_ms=5000)
    assert reduce_clip(clip,clip,1000,2000)
    program=shader(s,Fraction(1),Fraction(60),5)
    lines=program.splitlines()
    data=bytes.fromhex(lines[lines.index('//!TEXTURE Pose')+5])
    table=np.frombuffer(data,'<f4').reshape(-1,2,4)
    for i in range(5):
        ms=1000+Fraction(1000*i,60)+Fraction(1,2)      # half a millisecond into the frame, like the painter
        pose=sampled_transform(_DEFAULTS,clip['effects'],ms)
        np.testing.assert_allclose(table[i],affine(pose,320,180),atol=1e-7)
    assert sampled_transform(_DEFAULTS,clip['effects'],1000)['position_x']!=.75


def test_sparse_partitions_keep_clean_cuda_parts_and_honor_half_open_masks():
    from types import SimpleNamespace
    from twobyteasr.exports.parallel_video_export import effect_partitions
    mask=replace(ObjectMask.new(8000,Shape.box('ellipse',(.2,.2,.7,.8)),11000),use='grade')
    s=scene([mask])
    runs=clean_runs(s,Fraction(0),Fraction(60),1200)
    assert runs==[(0,480,False),(480,660,True),(660,1200,False)]
    job=SimpleNamespace(duration_seconds=20,export_context={'native_windows':dict(runs=runs)})
    assert effect_partitions(job,Fraction(60),3)==[(0,480),(480,660),(660,1200)]


def test_bitmap_interpolation_uploads_only_two_distinct_keys():
    alpha=np.zeros((32,48),np.uint8)
    alpha[2:12,5:16]=255
    a=Shape.bitmap(alpha)
    alpha[16:21,20:29]=120
    b=Shape.bitmap(alpha)
    m=ObjectMask('b',(Key(0,a),Key(500,b)),use='replace',end_ms=1000,feather=1.5)
    tiles=Tiles(1)
    rows,pairs=sample_mask(m,range(0,1000,10),(320,180),tiles,None)
    assert len(tiles.rows)==2 and len(pairs)==len(rows)==200
    assert rows[51][2]==pytest.approx(.5)
    assert blur_weights(1.5).sum()==pytest.approx(1)
    source=shader(scene([m]),Fraction(0),Fraction(60),60)
    assert 'bitmapSample' in source and '//!SAVE FeatherY0' in source


def test_colour_masks_use_source_coordinates_before_affine_and_text():
    m=replace(ObjectMask.new(0,Shape.box('rect',(.2,.3,.7,.8)),1000),use='replace')
    s=scene([m,replace(m,use='grade')])
    text=np.full((2,3,4),255,np.uint8)
    code=shader(s,Fraction(0),Fraction(60),3,captions=[((1,2),text)]*3)
    assert code.count('//!HOOK MAIN')==1
    assert code.index('c.rgb=mix(c.rgb,vec3(0.')<code.index('dot(c.rgb,vec3(0.299')
    assert 'sourceColor(pt,center)' in code and 'texelFetch(Letter' in code
    with pytest.raises(InterruptedError):
        shader(s,Fraction(0),Fraction(60),3,cancelled=lambda:True)


def test_caption_events_reuse_static_pixels_and_sample_timed_effects(tmp_path):
    from twobyteasr.exports.gpu_caption_tiles import samples
    ass=tmp_path/'cue.ass'
    ass.write_text('[Events]\nFormat: Start,End,Effect,Text\nDialogue: 0:00:00.10,0:00:00.30,,Still\n'
                   r'Dialogue: 0:00:00.40,0:00:00.60,,{\move(10,20,20,20)}Moving'+'\n')
    assert samples(ass,Fraction(0),Fraction(20),13)==[None,None,2,2,2,2,None,None,8,9,10,11,None]


def test_millisecond_flv_index_preserves_payload_and_separate_stream_delay(tmp_path):
    import av
    from twobyteasr.exports.gpu_flv_index import index_video
    source=tmp_path/'source.flv'
    with av.open(str(source),'w') as out:
        stream=out.add_stream('libx264',rate=60,options={'preset':'ultrafast','bf':'0'})
        stream.width,stream.height=128,72
        for i in range(12):
            img=np.full((72,128,3),i*10,np.uint8)
            for packet in stream.encode(av.VideoFrame.from_ndarray(img,format='rgb24')):
                out.mux(packet)
        for packet in stream.encode():out.mux(packet)
    dest=tmp_path/'indexed.mp4'
    count,delay=index_video(source,dest,60,None)
    assert count==12 and delay==0
    with av.open(str(dest)) as mux:
        assert [f.pts*f.time_base for f in mux.decode(video=0)]==[Fraction(i,60) for i in range(12)]
    with pytest.raises(NativeRouteUnavailable):
        index_video(source,tmp_path/'wrong.mp4',24,None)

def test_pen_motion_uses_shared_key_edges_and_bounded_scanline_lists():
    from twobyteasr.exports.gpu_pen_edges import PenEdges
    a=Shape.pen([(.2,.1,.2,.1,.2,.1),(.7,.3,.7,.3,.7,.3),(.4,.8,.4,.8,.4,.8)])
    b=Shape.pen([(.3,.2,.3,.2,.3,.2),(.8,.4,.8,.4,.8,.4),(.5,.9,.5,.9,.5,.9)])
    mask=ObjectMask('p',(Key(0,a),Key(900,b)),use='replace',end_ms=1000)
    pens=PenEdges((320,180))
    tiles=Tiles(1)
    rows,_=sample_mask(mask,range(100,800,10),(320,180),tiles,None,pens)
    assert len(pens.cache)==1 and not tiles.rows
    assert all(row[0]==5 for row in rows[1::2])
    assert 'float pen0' in shader(scene([mask]),Fraction(0),Fraction(60),60)


def test_quantized_rotation_contour_matches_qt_white_silhouette():
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage,QPainter
    from twobyteasr.exports.video_export import paint_layer
    from twobyteasr.exports.gpu_geometry import raster_edges
    w,h=640,360
    y,x=np.mgrid[0:h,0:w]+.5
    for deg in (-22,4.77,22,90):
        pose=dict(_DEFAULTS,rotation=deg,position_x=.58,scale_x=.81,scale_y=.88)
        image=QImage(w,h,QImage.Format_ARGB32)
        image.fill(Qt.white)
        dst=QImage(w,h,QImage.Format_ARGB32_Premultiplied)
        dst.fill(Qt.black)
        with QPainter(dst) as painter:
            painter.setRenderHint(QPainter.SmoothPixmapTransform)
            paint_layer(painter,w,h,image,dict(transform=pose))
        ref=np.frombuffer(dst.constBits(),np.uint8).reshape(h,w,4)[:,:,0]>127
        corners=np.asarray(raster_edges(pose,w,h)).reshape(4,2)
        inside=np.ones((h,w),bool)
        for (a,b),(c,d) in zip(corners,np.roll(corners,-1,axis=0)):
            inside&=(c-a)*(y-b)-(d-b)*(x-a)>=0
        assert np.count_nonzero(inside!=ref)<=8


def test_shared_command_keeps_both_gpu_windows_and_unique_output_labels():
    from twobyteasr.exports.gpu_parallel_command import shared_effect_command
    def part(vulkan):
        opts=['-init_hw_device','vulkan=fx:0,disable_multiplane=1','-filter_hw_device','fx'] if vulkan else ['-init_hw_device','cuda=fx:0,primary_ctx=1']
        device='vulkan' if vulkan else 'cuda'
        return ['ffmpeg','-y',*opts,'-hwaccel',device,'-hwaccel_device','fx','-hwaccel_output_format',device,'-i','clip',
                '-filter_complex','[0:v:0]null[fxvideo]','-map','[fxvideo]','-an','-frames:v','123',
                '-c:v','h264_nvenc','-progress','pipe:1','-nostats',device+'.mp4']
    cmd=shared_effect_command([part(False),part(True)])
    assert cmd.count('-init_hw_device')==2 and cmd.count('-c:v')==2 and cmd.count('-progress')==1
    assert '[0:v:0]null[part0];[1:v:0]null[part1]' in cmd
    assert cmd[cmd.index('-hwaccel_device')+1]=='cleangpu'


def test_compiled_shader_cache_is_private_and_never_promotes_pixel_inputs(tmp_path, monkeypatch):
    from twobyteasr.exports import gpu_shader_cache as cache
    from twobyteasr.exports.gpu_window_command import check_shader_result
    from twobyteasr.exports.export_failure import ProcessEvidence
    shared=tmp_path/'cache'
    monkeypatch.setattr(cache,'_directory',lambda _:shared)
    prefix=cache.private_prefix('ffmpeg',tmp_path/'a.hook')
    binary=prefix.parent/'program-0123456789abcdef'
    binary.write_bytes(b'abcd')
    (prefix.parent/'mask.pgm').write_bytes(b'pixels')
    cache.retain_programs('ffmpeg',tmp_path)
    second=cache.private_prefix('ffmpeg',tmp_path/'b.hook')
    assert (second.parent/binary.name).read_bytes()==b'abcd' and not (shared/'mask.pgm').exists()
    (second.parent/binary.name).write_bytes(b'private')
    assert (shared/binary.name).read_bytes()==b'abcd'
    with pytest.raises(NativeRouteUnavailable):
        check_shader_result(ProcessEvidence('', errors=['[libplacebo] [error] failed to parse shader']))


def test_cross_kind_keys_share_endpoint_tiles_without_per_frame_raster():
    a=Shape.box('rect',(.2,.2,.6,.8))
    b=Shape.box('ellipse',(.4,.3,.8,.9))
    mask=ObjectMask('cross',(Key(0,a),Key(1000,b)),use='grade',end_ms=1001)
    tiles,boxes=Tiles(1),[]
    rows,pairs=sample_mask(mask,range(10,1000,10),(320,180),tiles,None,cross_boxes=boxes)
    assert len(tiles.rows)==2 and len(pairs)==len(boxes)==len(rows)==198
    assert all(row[0]==6 for row in rows[1::2])
    assert 'readBox0' in shader(scene([mask]),Fraction(0),Fraction(60),60)


def test_foreground_only_uses_gpu_exactly_while_there_are_letters():
    mask=replace(ObjectMask.new(0,Shape.box('ellipse',(.2,.2,.7,.8)),20000),use='foreground')
    view=[None]*480+[480]*180+[None]*540
    assert clean_runs(scene([mask]),Fraction(0),Fraction(60),1200,captions=view)==[
        (0,480,False),(480,660,True),(660,1200,False)]
    animated=list(range(300))
    assert clean_runs(scene([mask]),Fraction(0),Fraction(60),300,captions=animated)==[
        (0,128,True),(128,256,True),(256,300,True)]


def test_old_gpu_route_can_recover_without_approximating_rotated_or_physics_keys():
    from twobyteasr.exports.native_frame_windows import legacy_device_spec
    s=scene(curves={'scale_x':[[0,1.,'linear'],[900,1.3,'ease-in']]})
    spec=dict(s,curves=s['effects']['video_keyframes'],geometry=True,path='clip.mp4',decode_path='clip.mp4',
              device_key=('ffmpeg',1,'vulkan-cuda'))
    assert not legacy_device_spec(spec)['shader_gpu']
    assert legacy_device_spec(dict(spec,transform=dict(_DEFAULTS,rotation=22))) is None
    assert legacy_device_spec(dict(spec,effects=dict(s['effects'],video_keyframe_modifiers={'scale':{'kind':'bounce'}}))) is None
