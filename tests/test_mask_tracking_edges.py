"""Per-frame defaults, colour guidance, moving silhouettes and worker fallbacks."""
import numpy as np
import pytest
from PIL import Image
from twobyteasr.timeline.object_masks import Shape, interpolate
from twobyteasr.media import sam2_engine as engine, smart_object_mask as masks
from twobyteasr.media.mask_alpha_region import AlphaRegion, unpack_regions


def test_sparse_pose_has_no_translucent_copy_of_both_arms():
    a=np.zeros((42,56),np.uint8)
    a[4:38,20:34]=255
    a[5,3:50]=a[36,3:50]=255  # same outer box with different inner pose
    b=a.copy()
    a[11:15,4:21]=255
    b[24:28,4:21]=255
    m=interpolate(Shape.bitmap(a),Shape.bitmap(b),.5,(56,42))
    assert m[12,7]==m[25,7]==0 and m[20,25]==255


def test_identical_moving_soft_crop_preserves_native_coverage():
    a=np.zeros((20,35),np.uint8);a[5:15,2:12]=255;a[5:15,1]=70
    b=np.roll(a,10,axis=1)
    np.testing.assert_array_equal(interpolate(Shape.bitmap(a),Shape.bitmap(b),.5,(35,20)),np.roll(a,5,axis=1))


def test_rgb_guidance_follows_equal_brightness_different_hues():
    torch=pytest.importorskip('torch')
    from scripts.mask_rgb_refine import refine
    rgb=torch.zeros(12,20,3,dtype=torch.uint8)
    rgb[:,:10,0]=200;rgb[:,10:,1]=102  # BT.601 luma ~60 on either side
    logits=torch.full((1,1,12,20),-5.)
    logits[:,:,:,:9]=5;logits[:,:,:,9:11]=0
    out=refine(logits,rgb)[0,0]
    assert out[6,9]>.68 and out[6,10]<.32
    assert torch.all(out[:,4]>.99) and torch.all(out[:,16]<.01)


def test_checked_optional_weights_and_explicit_ultra(tmp_path,monkeypatch):
    import hashlib
    p=tmp_path/'light.pt'
    monkeypatch.setattr(engine,'efficient_model_path',lambda:p)
    monkeypatch.setattr(engine,'EFFICIENT_SIZE',4)
    monkeypatch.setattr(engine,'EFFICIENT_SHA256',hashlib.sha256(b'good').hexdigest())
    assert engine.tracking_weights('standard') is None
    p.write_bytes(b'bad!')
    assert engine.tracking_weights('standard') is None and not engine.light_file_present()
    p.write_bytes(b'good')
    import os
    st=p.stat();os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns+10000000))
    assert engine.tracking_weights('standard')==p and engine.tracking_weights('ultra') is None


def test_nvdec_falls_back_at_last_emitted_pts(monkeypatch):
    from contextlib import nullcontext
    import av
    source=masks.VideoFrames('test')
    source.hardware=True
    monkeypatch.setattr(av,'open',lambda *a,**kw:nullcontext('gpu'))
    calls=[]
    def walk(anchor,sign,low,high,cancel,*,reader=None,**kw):
        calls.append((reader,anchor))
        if reader:
            yield masks.Frame(200,None,100)
            raise OSError('device lost')
        yield masks.Frame(300,None,100)
    monkeypatch.setattr(source,'_walk',walk)
    assert [f.ms for f in source.walk(100,1,100,400,lambda:False)]==[200,300]
    assert calls==[('gpu',100),(None,200)]


def test_region_wire_bounds_and_writing_source_coordinates():
    p=np.array([[0,128,0],[0,255,0]],np.uint8)
    m=unpack_regions((12,10),[(4,5,7,7)],p.tobytes())[0]
    assert m.bitmap().crop==(5,5,6,7)
    assert m.at((5,5,7,6)).tolist()==[[128,0]]
    with pytest.raises(ValueError):unpack_regions((1,1),[(0,0,2,1)],b'xx')
    with pytest.raises(ValueError):unpack_regions((1,1),[(0,0,1,1)],b'xx')


def test_viewport_escape_reseeds_only_the_unaccepted_suffix():
    rgb=np.zeros((200,200,3),np.uint8);old=np.zeros((200,200),np.uint8)
    obj=engine.Engine([])
    obj._viewport=(50,50,150,150);obj._last_view_seed=(rgb,old);obj._light='verified'
    calls=[]
    def ask(images,**kw):
        if obj._viewport:
            return [(AlphaRegion((100,100),b,np.full((b[3]-b[1],b[2]-b[0]),255,np.uint8)),True,0)
                    for b in ((40,40,50,50),(86,40,98,50))]
        calls.append(len(images))
        return [('full',True,0)]
    obj._next_batch=ask
    obj._send_seed=lambda im,a,**kw:calls.append(tuple(np.argwhere(a).min(axis=0)))
    result=obj.next_batch([rgb,rgb],with_reasons=True)
    assert result[0][0].box==(90,90,100,100) and result[1][0]=='full'
    assert calls==[(90,90),1] and obj._viewport is None


def test_tracked_hand_that_separates_from_torso_is_preserved():
    prev=np.zeros((80,100),np.uint8)
    prev[10:72,28:65]=255;prev[32:41,64:79]=255
    current=prev.copy();current[32:41,64:68]=0
    assert masks.clean_model_alpha(current,previous=prev)[35,72]==255
    assert not masks._may_have_text_tail(current,np.zeros((*current.shape,3),np.uint8),100)


def test_failed_light_seed_restores_full_base_frame():
    rgb=np.zeros((608,1080,3),np.uint8)
    alpha=np.zeros((608,1080),np.uint8)
    alpha[290:330,515:555]=255
    obj=engine.Engine([])
    seeds=[]
    def seed(im,plane,*,side,light=None):
        seeds.append((im.shape,plane.shape,light))
        obj.tracking_label='SAM 2.1 · 轻模型回退' if light else engine.LABEL
    obj._send_seed=seed
    obj.seed(rgb,alpha,side=1024,light='verified')
    assert seeds[0][0][:2]!=(608,1080) and seeds[0][-1]=='verified'
    assert seeds[-1]==(rgb.shape,alpha.shape,None)
    assert obj._viewport is None and '回退' in obj.tracking_label


def test_large_text_gate_requires_a_strip_with_glyphs():
    alpha=np.zeros((450,700),np.uint8);alpha[42:420,200:600]=255
    alpha[150:159,60:205]=255
    rgb=np.full((450,700,3),40,np.uint8)
    assert not masks._may_have_text_tail(alpha,rgb,1080,608)
    rgb[152:157,61:199:4]=255
    assert masks._may_have_text_tail(alpha,rgb,1080,608)
