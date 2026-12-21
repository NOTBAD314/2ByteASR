"""Cold NVDEC route invariants, independent of the presence of a GPU."""
from types import SimpleNamespace
import threading
import zlib

import numpy as np
import pytest

from scripts.mask_nvdec import _samples, _windows
from twobyteasr.media import mask_stream_host, mask_track_cache
from twobyteasr.media.smart_object_mask import Frame
from twobyteasr.timeline.object_masks import ObjectMask, Key, Shape


def test_vfr_includes_manual_and_last_only_once():
    times = (0,17,33,53,71,86,104,117)
    stream = SimpleNamespace(time_base=.001, start_time=0, average_rate=60)
    reader = SimpleNamespace(start_time=100000, seek=lambda *a,**kw:None,
                             decode=lambda s:iter(SimpleNamespace(pts=t+100,duration=17) for t in times))
    rows = list(_samples(reader,stream,0,120,4,{33},threading.Event()))
    assert [(stamp,duration) for stamp,duration,_ in rows]==[(0,17),(33,20),(71,15),(117,17)]
    assert list(_windows(8234,150,10000,-1))==[(4235,8235),(235,4235),(150,235)]


def test_late_seek_is_not_cached_as_a_complete_walk():
    stream = SimpleNamespace(time_base=.001,start_time=0,average_rate=60)
    reader = SimpleNamespace(start_time=0, seek=lambda *a,**kw:None,
                             decode=lambda s:iter([SimpleNamespace(pts=200,duration=16)]))
    with pytest.raises(ValueError):
        list(_samples(reader,stream,150,500,4,{},threading.Event()))


@pytest.mark.parametrize('cancel', [True, False])
def test_cancel_while_waiting_and_manual_barrier(tmp_path,cancel):
    video = tmp_path/'source'
    video.touch()
    frame = Frame(0,np.zeros((48,64,3),np.uint8),17)
    alpha = np.zeros((48,64),np.uint8)
    alpha[4:40,8:44]=200
    source = SimpleNamespace(path=video, at=lambda stamp: Frame(stamp,frame.rgb,17))
    mask = ObjectMask.new(0, Shape.bitmap(alpha)).with_keys([Key(67,Shape.box('rect',(.2,.2,.8,.8)))])
    manual = {key.ms:key for key in mask.keys}
    calls, keys = [], []
    stop = threading.Event()
    tile = zlib.compress(alpha[4:40,8:44].tobytes())
    def ask(options, payload=None):
        op = options['op']
        calls.append(op)
        if op=='track_chunk':
            if calls.count(op)>1:
                return dict(done=True), b''
            if cancel:
                stop.set()
            return dict(done=False, rows=[(t,17,(8,4,44,40),len(tile)) for t in (67,134)]),tile*2
        if op=='track_open':
            assert options['manual']==[0,67]
        return {},b''
    engine = SimpleNamespace(_ask=ask,stream_metrics=[])
    run = mask_stream_host.accelerated(engine,source,frame,alpha,manual,mask,[1],0,151,stop.is_set,
                                      lambda *a:None,lambda *a:True,keys,2,'test')
    assert calls[-1]=='track_close' and run.cancelled==cancel
    assert [k.ms for k in run.keys] == ([] if cancel else [134])
    if not cancel:
        np.testing.assert_array_equal(ObjectMask.new(134,run.keys[0].shape).alpha(134,(64,48)),alpha)


def test_worker_components_participate_in_cache_identity(tmp_path):
    file = tmp_path/'video'
    file.touch()
    source=SimpleNamespace(path=file,max_side=1080)
    mask = ObjectMask.new(0,Shape.box('rect',(.2,.3,.5,.7)))
    def key(profile):
        return mask_track_cache.run_id(source,0,mask,'both',0,10,1,file,file,profile=profile)
    first=key('standard')
    (tmp_path/'mask_motion_cuda.py').write_text('new')
    assert first != key('standard') != key('ultra')
