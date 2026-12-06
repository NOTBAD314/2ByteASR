from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageFilter
from PySide6.QtGui import QImage

from twobyteasr.timeline.object_masks import ObjectMask, Shape, region_patch, effect_size
from twobyteasr.playback.masked_picture import adjustment_result, masked_picture
from twobyteasr.playback.color_grading_engine import rgba_array, rgba_image
from twobyteasr.media import mask_track_cache as cache
from twobyteasr.media.smart_object_mask import Frame, _adaptive_keys, _prefetch_walk


def selection(use='blur', **kwargs):
    return replace(ObjectMask.new(10,Shape.box('rect',(.25,.25,.75,.75)),110),use=use,**kwargs)


@pytest.mark.parametrize('invert',[False,True])
@pytest.mark.parametrize('strength',[4,32,64])
def test_blur_matches_whole_image_filter_without_roi_seams(invert,strength):
    rgb = np.random.default_rng(9).integers(0,256,(96,144,3),dtype='uint8')
    picture = Image.fromarray(rgb)
    mask = selection(feather=3,invert=invert,strength=strength)
    filtered = picture.filter(ImageFilter.BoxBlur(effect_size(picture.size,strength,'blur')))
    expected = Image.composite(filtered,picture,Image.fromarray(mask.alpha(10,picture.size)))
    bounds,patch = region_patch(picture,mask,10)
    result = picture.copy()
    result.paste(patch,bounds[:2],patch.getchannel('A'))
    np.testing.assert_array_equal(expected,result)
    raw = QImage(rgb.data,144,96,432,QImage.Format_RGB888)
    actual = rgba_array(masked_picture(raw,[mask],10))[...,:3]
    np.testing.assert_array_equal(expected,actual)
    assert masked_picture(raw,[mask],110).cacheKey() == raw.cacheKey()


def test_mosaic_proxy_uses_the_export_grid():
    from twobyteasr.timeline.object_masks import spatial_patch
    full = (1920,1080)
    width,height = 800,450
    cols = np.tile(np.arange(width,dtype=np.uint16)%251,(height,1)).astype('uint8')
    picture = Image.fromarray(cols)
    result = np.asarray(spatial_patch(picture.crop,picture.size,(0,0,width,height),'mosaic',32,full))
    edges = np.flatnonzero(np.diff(result[100]))+1
    cells = int(np.ceil(full[0]/effect_size(full,32,'mosaic')))
    expected = np.flatnonzero(np.diff(np.floor((np.arange(width)+.5)*cells/width)))+1
    np.testing.assert_array_equal(edges,expected)


def test_mosaic_default_and_legacy_boxes_survive_roundtrip():
    mask = selection('mosaic')
    row = mask.to_dict()
    assert 'strength' not in row
    assert ObjectMask.from_dict(row) == mask
    assert effect_size((1920,1080),mask.strength,'mosaic') == 31
    assert ObjectMask.from_dict(replace(mask,strength=48).to_dict()).strength == 48
    from twobyteasr.exports.video_export import _without_unused_masks
    boxes = [{'id':'old','kind':'blur','keyframes':[]}]
    clip = {'effects':{'redactions':boxes,'object_masks':[selection('none').to_dict(),row]}}
    _without_unused_masks([{'clips':[clip]}])
    assert clip['effects'] == {'redactions':boxes,'object_masks':[row]}


def test_adjustment_masks_clip_at_source_time_and_preserve_transparency():
    source = np.full((20,40,4),[12,24,36,128],np.uint8)
    grade = np.full_like(source,[66,78,90,128])
    rows = [selection('adjust').to_dict()]
    for ms in (9,10,109,110):
        out = rgba_array(adjustment_result(rgba_image(source),rgba_image(grade),rows,ms))
        expected = source.copy()
        if 10 <= ms < 110:
            expected[5:15,10:30] = grade[5:15,10:30]
        np.testing.assert_array_equal(out,expected)


def test_binding_to_a_legacy_generated_adjustment_can_be_undone():
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.timeline.object_masks import mask_command
    project = SubtitleProject(media=StudioMedia('generator.mkv','调整图层',1000,width=64,height=40))
    project.validate()
    track=project.video_tracks[0]
    clip=track.clips[0]
    project.media_pool[0].video_metadata['generator']={'kind':'adjustment'}
    original=dict(clip.effects)
    mask=selection('adjust')
    command=mask_command(project,track.id,clip.id,mask.id,mask,'限制调整层')
    command.redo()
    assert clip.effects['fxLayer']=='adjustment' and clip.effects['object_masks']==[mask.to_dict()]
    command.undo()
    assert clip.effects==original


def test_out_of_range_bound_adjustment_does_not_revert_to_full_frame():
    from twobyteasr.exports.effect_range import reduce_clip
    clip = {'effects':{'colorAdjustmentV1':True,'object_masks':[selection('adjust').to_dict()]}}
    assert reduce_clip(clip,{'timeline_in_ms':0,'source_in_ms':0,'timeline_out_ms':1000},200,300)
    assert clip['effects']['object_masks'][0]['end_ms']==110


def test_cache_invalidates_manual_seed_and_cancel_is_atomic(tmp_path):
    media=tmp_path/'movie';media.write_bytes(b'same input')
    src=SimpleNamespace(path=media,max_side=800)
    def identity(mask):return cache.run_id(src,10,mask,'forward',0,110,3,media,media)
    m=selection()
    token=identity(m)
    assert token == identity(replace(m,feather=7))
    assert token != identity(replace(m,keys=(replace(m.keys[0],shape=Shape.box('ellipse',(.1,.2,.5,.8))),)))
    keys=(replace(m.keys[0],manual=False),)*36
    stop=iter([False,True])
    cache.write(tmp_path,token,keys,[10,109,109,110],lambda:next(stop))
    assert cache.read(tmp_path,token,lambda:False) is None
    cache.write(tmp_path,token,keys,[10,109,109,110],lambda:False)
    assert cache.read(tmp_path,token,lambda:False)==(keys,[10,109,109,110])
    assert cache.read(tmp_path,token,lambda:True) is None


def test_fast_keys_retain_manual_last_and_reanchor_on_motion():
    frames=[Frame(i,np.full((36,64,3),255 if i>=6 else 0,np.uint8)) for i in range(20)]
    keyed=[frame.ms for frame,keep in _adaptive_keys(frames,{4}) if keep]
    assert keyed == [0,4,6,16,19]


def test_native_matte_uses_cached_keys_on_the_export_clock():
    from fractions import Fraction
    from pathlib import Path
    import av
    from twobyteasr.exports.native_mask_mattes import prepared_mattes
    from twobyteasr.timeline.object_masks import Key
    mask = selection(feather=2,invert=True).with_keys([Key(90,Shape.box('ellipse',(.1,.1,.4,.4)))])
    clip = dict(id='clip',asset_id='v',source_in_ms=10,source_out_ms=110,
                timeline_in_ms=200,timeline_out_ms=300,effects={'object_masks':[mask.to_dict()]})
    graph = dict(video_tracks=[{'clips':[clip]}],media_pool=[dict(asset_id='v',video_metadata={'width':64,'height':40})])
    with prepared_mattes(graph,Fraction(1,5),Fraction(50),5,None) as mattes:
        path,begin,still = mattes['clip'][mask.id]
        assert Fraction(begin) == Fraction(1,100) and not still
        with av.open(path) as mux:
            frames = [f.to_ndarray(format='gray') for f in mux.decode(video=0)]
        assert len(frames)==5
        for n,frame in enumerate(frames):
            np.testing.assert_array_equal(frame,mask.alpha(10+20*n,(64,40)))
    assert not Path(path).exists()


def test_player_gpu_route_verifies_hooks_and_releases_only_its_file_option(tmp_path):
    from pathlib import Path
    from twobyteasr.playback.mpv_mask_pass import MpvMaskPass

    class Player:
        running = True
        _subtitle_binding_epoch = 1
        active = []
        def _post(self, action, **options):
            action()
            return True
        def _send(self, command):
            self.active = command[-1]
        def get_property(self, name, default=None):
            if name == 'current-vo': return 'gpu-next'
            if name == 'path': return str(tmp_path/'v.mp4')
            if name == 'video-out-params': return {'w':144,'h':96}
            if name == 'file-local-options/glsl-shaders': return self.active
            if name == 'vo-passes':
                code = Path(self.active[0]).read_text(encoding='utf8')
                return {'fresh':[{'desc':s[8:]} for s in code.splitlines() if s.startswith('//!DESC ')]}
    ctrl, route = Player(), MpvMaskPass()
    layer = dict(source_path=str(tmp_path/'v.mp4'),source_w=144,source_h=96,source_in_ms=10,
                 source_out_ms=110,mask_forced_base=True,effects={})
    masks = [selection('blur',feather=2)]
    assert not route.ready(ctrl,layer,masks)
    owned = Path(ctrl.active[0])
    assert route.ready(ctrl,layer,masks) and owned.is_file()
    ctrl.active.append('other.glsl')
    assert not route.ready(ctrl,dict(layer,source_out_ms=111),masks)
    assert ctrl.active == ['other.glsl'] and not owned.exists()


def test_cancel_stops_prefetch_and_closes_decoder():
    import threading
    stop,closed=threading.Event(),threading.Event()
    def walk(*args):
        try:
            for n in range(120):
                if args[-1](): return
                yield n
        finally:closed.set()
    stream=_prefetch_walk(SimpleNamespace(walk=walk),0,1,0,120,stop.is_set)
    assert next(stream)==0
    stop.set()
    assert list(stream)==[] and closed.wait(.5)

