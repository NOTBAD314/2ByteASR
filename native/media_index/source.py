"""Bounded, seekable source shared by PyAV, probing and idle verification."""
import hashlib
import io
import json
import os
import secrets
import time
from collections import OrderedDict
from pathlib import Path

from bridge import stamp

CHUNK = 256 * 1024


class Blocks:
    def __init__(self, path, *, delay=0., rate=0, offline=lambda: False, stop=lambda: False):
        self.path = Path(path)
        self.token = stamp(path)
        self.size = self.token[2]
        self.delay, self.rate, self.offline, self.stop = delay, rate, offline, stop
        self.data = OrderedDict()
        self.bytes = self.hits = self.reads = 0
        self.file = self.path.open('rb', buffering=0)
        self.digest = hashlib.sha256()
        self.hashed = 0
        self.verified = None

    def check(self):
        if self.stop():
            raise InterruptedError('stale request')
        if self.offline() or self.token != stamp(self.path):
            raise OSError('source disconnected or replaced')

    def block(self, index):
        if self.stop():
            raise InterruptedError('stale request')
        if self.offline():
            raise OSError('offline')
        if index in self.data:
            self.hits += 1
            self.data.move_to_end(index)
            return self.data[index]
        offset = index * CHUNK
        if offset >= self.size:
            return b''
        length = min(CHUNK, self.size-offset)
        until = time.monotonic()+self.delay+(length/self.rate if self.rate else 0.)
        while time.monotonic() < until:
            if self.stop():
                raise InterruptedError('cancelled')
            time.sleep(min(.01, max(0., until-time.monotonic())))
        if self.file.tell() != offset:
            self.file.seek(offset)
        buf = self.file.read(length)
        if len(buf) != length:
            raise OSError('short source read')
        self.reads += 1
        self.bytes += length
        self.data[index] = buf
        if len(self.data) > 32:
            self.data.popitem(last=False)
        return buf

    def cursor(self):
        return Cursor(self)

    def advance(self, count=1):
        self.check()
        for _ in range(count):
            if self.hashed == self.size:
                break
            b = self.block(self.hashed//CHUNK)
            self.digest.update(b)
            self.hashed += len(b)
        if self.hashed == self.size:
            self.check()
            self.verified = self.digest.hexdigest()
        return self.verified

    def identify(self, info):
        # Fast checks are hints, never a cross-session authority.
        h = hashlib.sha256(json.dumps([self.token,info],sort_keys=True).encode())
        for i in sorted({0,self.size//(2*CHUNK),max(0,self.size-1)//CHUNK}):
            h.update(self.block(i)[:16384])
        self.hint = h.hexdigest()
        small = self.size <= 4*1024*1024 and not (self.delay or self.rate or str(self.path).startswith(chr(92)*2))
        self.advance(16 if small else 1)
        return self.verified or hashlib.sha256(h.digest()+secrets.token_bytes(32)).hexdigest()

    def close(self):
        self.file.close()
        self.data.clear()


class Cursor(io.RawIOBase):
    def __init__(self, blocks):
        self.blocks = blocks
        self.pos = 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=os.SEEK_SET):
        pos = (0,self.pos,self.blocks.size)[whence]+offset
        if pos < 0:
            raise OSError('invalid seek')
        self.pos = pos
        return pos

    def readinto(self, out):
        if not out or self.pos >= self.blocks.size:
            return 0
        index, offset = divmod(self.pos, CHUNK)
        data = self.blocks.block(index)
        size = min(len(out),len(data)-offset)
        out[:size] = data[offset:offset+size]
        self.pos += size
        return size
