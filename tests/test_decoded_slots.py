import gc
import os
import pytest

@pytest.mark.skipif(os.name!='nt',reason='Windows named mapping transport')
def test_held_qimages_survive_slot_reuse_seek_and_unmap():
    from multiprocessing.shared_memory import SharedMemory
    from PySide6.QtGui import QImage
    from twobyteasr.playback.decoded_slots import DecodedSlots
    ring=SharedMemory(create=True,size=3*16)
    try:
        for i in range(3):
            ring.buf[i*16:(i+1)*16]=bytes([i+25,20,15,255])*4
        acks=[]
        reader=DecodedSlots(ring.name,16,3,acks.append)
        def image_at(n):
            pixels=reader.read(n,16)
            assert pixels.readonly
            return QImage(pixels,2,2,8,QImage.Format_ARGB32)
        first,second,third=(image_at(i) for i in range(3))
        assert acks==[2]
        ring.buf[32:48]=b'x'*16
        assert third.pixelColor(0,0).blue()==27
        del second
        gc.collect()
        assert 1 in acks and 0 not in acks
        ring.close()
        assert first.pixelColor(0,0).blue()==25
        del first
        gc.collect()
        assert 0 in acks
    finally:
        ring.close()
        ring.unlink()

@pytest.mark.skipif(os.name!='nt',reason='Windows named mapping transport')
def test_gc_returns_another_slot_during_new_lease(monkeypatch):
    import subprocess,sys
    script="""from multiprocessing.shared_memory import SharedMemory
import gc
from twobyteasr.playback import decoded_slots as m
ring=SharedMemory(create=True,size=48)
try:
    ack=[]
    pool=m.DecodedSlots(ring.name,16,3,ack.append)
    old=[pool.read(0,16)]
    old.append(old)
    del old
    original=m.np.frombuffer
    def allocating(*args,**kw):
        gc.collect()
        return original(*args,**kw)
    m.np.frombuffer=allocating
    new=pool.read(1,16)
    assert ack==[0]
    del new
    assert ack==[0,1]
finally:
    ring.close();ring.unlink()
"""
    subprocess.run([sys.executable,'-c',script],check=True,timeout=6)
