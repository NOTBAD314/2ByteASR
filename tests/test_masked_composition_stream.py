import threading
import time
from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtGui import QImage

from twobyteasr.playback.video_decode_pipe import PipeFrame
from twobyteasr.timeline.object_masks import ObjectMask, Shape


def test_slow_frame_survives_continuous_controller_updates(monkeypatch):
    from twobyteasr.studio import object_mask_ui as masks
    entered, finish, published = (threading.Event() for _ in range(3))
    original = masks._picture
    def slow(image, records, stamp, **options):
        entered.set()
        assert finish.wait(2)
        return original(image, records, stamp, **options)
    monkeypatch.setattr(masks, '_picture', slow)
    worker = masks.MaskFrameWorker(lambda *args: published.set())
    mask = replace(ObjectMask.new(0,Shape.box('rect',(.2,.1,.8,.9)),2000),use='cutout')
    layer = dict(clip_id='c',path='p',generation=1,decode_epoch=1,transform={},
                 effects={'object_masks':[mask.to_dict()]})
    state = dict(size=(128,64),display_rect=(0,0,128,64),base=True,project_ms=0,layers=[layer])
    try:
        worker.configure(state)
        pixels = memoryview(bytes([0,40,130,255])*128*64)
        worker.receive('c', PipeFrame(1,1,'p',0,0,128,64,pixels))
        assert entered.wait(1)
        version = worker.version
        for tick in range(1,5):
            worker.configure(dict(state, project_ms=tick*16, layers=[dict(layer,transform={'rotation':tick})]))
            time.sleep(.016)
        assert worker.version == version
        finish.set()
        assert published.wait(1)
        worker.configure(dict(state,publication_epoch=2))
        assert worker.version > version
    finally:
        finish.set()
        worker.close()
        worker.thread.join(2)


@pytest.mark.parametrize('use',['cutout','grade','replace','mosaic'])
def test_bgra_mask_preserves_decoder_pixels_and_matches_rgba_reference(use):
    from PIL import Image
    from twobyteasr.playback.masked_picture import masked_picture
    from twobyteasr.timeline.object_masks import region_patch
    rng = np.random.default_rng(118)
    rgba = rng.integers(0,256,(70,90,4),dtype=np.uint8)
    bgra = rgba[:,:,[2,1,0,3]].copy(order='C')
    image = QImage(bgra.data,90,70,360,QImage.Format_ARGB32)
    mask = replace(ObjectMask.new(0,Shape.box('ellipse',(.2,.1,.8,.9)),3000),
                   use=use,feather=2,replacement_color='#fa2059')
    expected = rgba.copy()
    if use == 'cutout':
        a = mask.alpha(0,(90,70))
        expected[:,:,3] = (expected[:,:,3].astype(np.uint16)*a+127)//255
        (x,y,r,b), patch = region_patch(rgba[:,:,:3], mask, 0)
        expected[y:b,x:r,:3] = np.asarray(patch.convert('RGB'))
        np.testing.assert_array_equal(expected[:,:,:3][a==255], rgba[:,:,:3][a==255])
        assert np.any(expected[:,:,:3][(a>0)&(a<255)] != rgba[:,:,:3][(a>0)&(a<255)])
    else:
        (x,y,r,b), patch = region_patch(rgba[:,:,:3],mask,0)
        roi = Image.fromarray(rgba[y:b,x:r,:3])
        roi.paste(patch.convert('RGB'),mask=patch.getchannel('A'))
        expected[y:b,x:r,:3] = roi
    result = masked_picture(image,[mask],0)
    assert result.format() == QImage.Format_ARGB32
    np.testing.assert_array_equal(np.frombuffer(result.constBits(),np.uint8).reshape(70,90,4),expected[:,:,[2,1,0,3]])
    np.testing.assert_array_equal(bgra,rgba[:,:,[2,1,0,3]])


def test_contiguous_span_opens_and_seeks_once(tmp_path,monkeypatch):
    import av
    from twobyteasr.exports.effect_stream import ordered_frames
    from twobyteasr.playback import video_decode_worker
    from PIL import Image
    source = tmp_path/'stream.mp4'
    with av.open(str(source),'w') as output:
        stream = output.add_stream('libx264',rate=60)
        stream.width,stream.height = 64,48
        for i in range(30):
            for packet in stream.encode(av.VideoFrame.from_image(Image.new('RGB',(64,48),(i*6,80,10)))):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    counts = dict(open=0,seek=0)
    original = video_decode_worker.open_decoder
    class Container:
        def __init__(self, mux): self.mux = mux
        def __getattr__(self, key): return getattr(self.mux,key)
        def seek(self,*args,**kwargs):
            counts['seek'] += 1
            self.mux.seek(*args,**kwargs)
    def counted(*args):
        mux, stream, backend = original(*args)
        counts['open'] += 1
        return Container(mux), stream, backend
    monkeypatch.setattr(video_decode_worker,'open_decoder',counted)
    clip=dict(id='c',track_id='v',asset_id='a',source_in_ms=0,source_out_ms=500,timeline_in_ms=0,timeline_out_ms=500,
              effects={},transform={},playback_rate=1.)
    asset=dict(canonical_source=str(source))
    plan=dict(start=0,width=64,height=48,fps=60,clips=[clip],assets={'a':asset},indexes={})
    graph=dict(width=64,height=48,video_tracks=[dict(id='v',clips=[clip])])
    frames=list(ordered_frames(plan,graph,False,None,[(0,30)]))
    assert counts == dict(open=1,seek=1)
    assert len(frames)==30 and frames[0][0].pixelColor(3,3).red()+140 < frames[-1][0].pixelColor(3,3).red()


def test_moved_cutout_only_has_pixels_inside_its_alpha():
    from twobyteasr.studio.object_mask_ui import MaskFrameWorker
    ready = threading.Event()
    frames = []
    def publish(image, rect, _):
        frames.append((image.copy(), rect))
        ready.set()
    mask = replace(ObjectMask.new(0,Shape.box('rect',(.25,.25,.75,.75)),2000),
                   use='cutout',above_text=True)
    clip = dict(clip_id='cut',path='v',generation=1,decode_epoch=1,
                transform=dict(position_x=.7,scale_x=.5,scale_y=.5),effects={'object_masks':[mask.to_dict()]})
    worker = MaskFrameWorker(publish)
    try:
        worker.configure(dict(size=(100,100),display_rect=(0,0,100,100),base=False,project_ms=0,layers=[clip]))
        frame = PipeFrame(1,1,'v',0,0,100,100,memoryview(bytes([16,48,200,255])*10000))
        worker.receive('cut',frame)
        assert ready.wait(1)
        image, rect = frames[0]
        assert rect.center().x() in (69,70) and image.pixelColor(1,1).alpha()==0
        assert image.pixelColor(image.width()//2,image.height()//2).getRgb()==(200,48,16,255)
        assert worker.edited['cut'][0] is frame
        worker.configure(None)
        assert not worker.edited
    finally:
        worker.close()
        worker.thread.join(2)



def test_single_extracted_shield_publishes_the_alpha_only_once():
    from twobyteasr.studio.object_mask_ui import MaskFrameWorker, FOREGROUND_SLOT
    received = []
    ready = threading.Event()
    def publish(image, rect, context):
        received.append((image.copy(), context))
        ready.set()
    mask = replace(ObjectMask.new(0,Shape.box('rect',(.4,.3,.7,.6)),1000),use='cutout',above_text=True)
    clip = dict(clip_id='top',path='v',generation=3,decode_epoch=2,transform={},
                effects={'object_masks':[mask.to_dict()]})
    worker = MaskFrameWorker(publish)
    try:
        worker.configure(dict(size=(100,100),display_rect=(0,0,100,100),base=False,project_ms=20,layers=[clip]))
        auxiliary = []
        worker.set_foreground_sink(auxiliary.append,'top')
        worker.receive('top',PipeFrame(2,3,'v',20,20,100,100,memoryview(bytes([3,14,55,255])*10000)))
        assert ready.wait(1)
        raster, context = received[-1]
        assert context['mask_overlay_slot']==FOREGROUND_SLOT and not auxiliary
        assert raster.pixelColor(50,40).alpha()==255 and raster.pixelColor(1,1).alpha()==0
    finally:
        worker.close()
        worker.thread.join(2)
