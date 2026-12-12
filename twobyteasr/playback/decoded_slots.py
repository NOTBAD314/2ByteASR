"""Read-only leases on a decoder's named Windows mapping.

One slot remains available even if every consumer retains its last two pictures.
A seek or child shutdown can close its writer mapping without revoking a picture.
"""
import mmap
import threading
import weakref
import numpy as np


class DecodedSlots:
    def __init__(self,name,stride,slots,release):
        self.mapping=mmap.mmap(-1,stride*slots,tagname=name,access=mmap.ACCESS_READ)
        self.stride,self.slots,self.release=stride,slots,release
        self.lock=threading.RLock()  # a cyclic GC finalizer may return a different slot inside read
        self.in_use=set()

    def read(self,slot,size):
        if not 0<=slot<self.slots or not 0<size<=self.stride:
            raise ValueError('invalid shared pixel slot')
        start=slot*self.stride
        with self.lock:
            if slot in self.in_use:
                raise ValueError('decoder reused a leased pixel slot')
            if len(self.in_use)<self.slots-1:
                data=np.frombuffer(self.mapping,dtype=np.uint8,count=size,offset=start)
                self.in_use.add(slot)
                weakref.finalize(data,self._done,slot)
                return memoryview(data)
        # The compositor can retain pictures for history/masks. Never block decoding
        # when all other slots are retained: this single picture owns an exact copy.
        data=memoryview(self.mapping[start:start+size])
        self.release(slot)
        return data

    def _done(self,slot):
        with self.lock:
            self.in_use.remove(slot)
        self.release(slot)
