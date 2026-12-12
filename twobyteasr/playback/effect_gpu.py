"""Runs ``effect_shaders`` plans on the GPU, in a process of its own (2026-12-09).

Before this, playback drew every effect and transition with PIL / NumPy on the composition thread of
the app: 32 ms a picture for one blur, 160 ms for three effects, and all of it competing with the
GUI thread for the interpreter lock. A separate process keeps that lock free and keeps a crashing
graphics driver away from the project. Pictures and requests travel through shared memory, and one
semaphore each way says they are there: every wait on a pipe would give the interpreter lock away and
queue for it again behind the GUI thread.

``shared()`` is the app's one session. It starts in the background the first time a project needs it;
until it answers, and for good where there is no Direct3D 11 (Mac), callers draw with the CPU engine.
"""
from __future__ import annotations

import ctypes
import os
import pickle
import struct
import sys
import threading
import time

MAX_PIXELS = 3840 * 2160
MAIL_BYTES = 1 << 20
START_TIMEOUT_S = 25.
FRAME_TIMEOUT_S = 2.
RETRY_AFTER_S = 20.
MAX_FAILURES = 3


def _put(mail, value):
    data = pickle.dumps(value, pickle.HIGHEST_PROTOCOL)
    if len(data) + 4 > MAIL_BYTES:
        raise ValueError('effect plan too large')
    mail.buf[:4 + len(data)] = struct.pack('<I', len(data)) + data


def _take(mail):
    length, = struct.unpack('<I', mail.buf[:4])
    return pickle.loads(bytes(mail.buf[4:4 + length]))


def _serve(pipe, mail_name, asked, answered):
    """The child process: one picture per request until the app goes away."""
    from multiprocessing import parent_process
    from multiprocessing.shared_memory import SharedMemory
    segment = mail = None
    try:
        from .effect_device import Device
        device = Device(software=os.environ.get('TWOBYTEASR_EFFECT_GPU') == 'software')
        mail = SharedMemory(name=mail_name)
        pipe.send((True, device.name))
        while True:
            if not asked.acquire(True, 2.):
                if not parent_process().is_alive():
                    return
                continue
            name, *work = _take(mail)
            try:
                if segment is None or segment.name != name:
                    if segment is not None:
                        segment.close()
                    segment = SharedMemory(name=name)
                anchor = ctypes.c_char.from_buffer(segment.buf)
                try:
                    device.execute(ctypes.addressof(anchor), *work)
                finally:
                    del anchor
                _put(mail, '')
            except Exception as error:  # noqa: BLE001 - reported to the app, which draws with the CPU
                _put(mail, f'{type(error).__name__}: {error}'[:1500])
            answered.release()
    except Exception as error:  # noqa: BLE001 - no usable Direct3D, or the app is gone
        try:
            pipe.send((False, f'{type(error).__name__}: {error}'[:1500]))
        except OSError:
            pass
    finally:
        for memory in (segment, mail):
            if memory is not None:
                memory.close()


class EffectSession:
    """One GPU process. ``render`` never starts it on the caller's time: see ``ready``."""

    def __init__(self):
        self.lock = threading.Lock()
        self.process = self.pipe = self.segment = self.mail = self.asked = self.answered = None
        self._buffers = []
        self.state = 'off'                 # off, starting, ready, failed
        self.renderer = ''
        self.error = ''
        self.failures = 0
        self.failed_at = 0.
        self.rendered = 0
        self.closed = False

    def ready(self):
        """True when a picture can go to the GPU now; otherwise makes sure it is being started."""
        if self.state == 'ready':
            return True
        if self.closed or self.state == 'starting' or self.failures >= MAX_FAILURES or not enabled():
            return False
        if self.state == 'failed' and time.monotonic() - self.failed_at < RETRY_AFTER_S:
            return False
        self.state = 'starting'
        threading.Thread(target=self._start, name='effect-gpu-start', daemon=True).start()
        return False

    def wait(self, seconds=START_TIMEOUT_S):
        """Tests and benchmarks: start now and wait for the answer."""
        end = time.monotonic() + seconds
        while not self.ready() and self.state == 'starting' and time.monotonic() < end:
            time.sleep(.01)
        return self.state == 'ready'

    def _start(self):
        import multiprocessing
        from multiprocessing.shared_memory import SharedMemory
        process = pipe = mail = asked = answered = None
        try:
            context = multiprocessing.get_context('spawn')
            mail = SharedMemory(create=True, size=MAIL_BYTES)
            asked, answered = context.Semaphore(0), context.Semaphore(0)
            pipe, child = context.Pipe()
            process = context.Process(target=_serve, args=(child, mail.name, asked, answered), daemon=True, name='effect-gpu')
            process.start()
            child.close()
            answer = pipe.recv() if pipe.poll(START_TIMEOUT_S) else (False, 'no answer from the GPU process')
        except Exception as error:  # noqa: BLE001 - the CPU engine draws instead
            answer = False, f'{type(error).__name__}: {error}'
        with self.lock:
            self.process, self.pipe, self.mail, self.asked, self.answered = process, pipe, mail, asked, answered
            if self.closed:
                self._stop()
            elif answer[0]:
                self.renderer, self.state = str(answer[1]), 'ready'
            else:
                self._failed(str(answer[1]))

    def _failed(self, error):
        self.error, self.state, self.failed_at = error, 'failed', time.monotonic()
        self.failures += 1
        self._stop()

    def _stop(self):
        process, pipe, memories = self.process, self.pipe, [self.mail]+[b[0] for b in self._buffers]
        self._buffers.clear()
        self.process = self.pipe = self.segment = self.mail = self.asked = self.answered = None
        if process is not None and process.is_alive():
            process.kill()
        if pipe is not None:
            pipe.close()
        for memory in memories:
            if memory is not None:
                memory.close()
                memory.unlink()

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()
            self.state = 'off'

    def _room(self, needed):
        from multiprocessing.shared_memory import SharedMemory
        import mmap
        for i,(segment,reader,pinned) in enumerate(self._buffers):
            if not pinned.is_set():
                if segment.size>=needed:
                    return segment,reader,pinned,i<2
                segment.close()
                segment.unlink()
                self._buffers.pop(i)
                break
        # At most two returned images borrow their segment. The spare can be copied when
        # an editor holds both of them; callers never wait for an old image to be collected.
        segment=SharedMemory(create=True,size=max(needed,1<<22))
        reader=mmap.mmap(-1,segment.size,tagname=segment.name,access=mmap.ACCESS_READ)
        pinned=threading.Event()
        borrow=len(self._buffers)<2
        self._buffers.append((segment,reader,pinned))
        return segment,reader,pinned,borrow

    def _ask(self, *request):
        _put(self.mail, request)
        self.asked.release()
        end = time.monotonic() + FRAME_TIMEOUT_S
        while not self.answered.acquire(True, .2):
            if not self.process.is_alive():
                raise EOFError('the GPU process ended')
            if time.monotonic() > end:
                raise TimeoutError('the GPU process did not answer')
        if message := _take(self.mail):
            raise RuntimeError(message)

    def render(self, pixels, size, plan, pictures=None):
        """``pixels`` (packed BGRA, straight alpha) after ``plan``: (bytes, size), or None when the GPU cannot.

        ``pictures``: further BGRA pictures the plan names (the previous one for datamosh).
        """
        if not plan.passes:
            return None
        width, height = size
        out_width, out_height = plan.size
        if not 0 < width * height <= MAX_PIXELS or not 0 < out_width * out_height <= MAX_PIXELS:
            return None
        import numpy as np
        room = max(width * height, out_width * out_height) * 4
        tables, offset = {}, room
        for name, array, kind in [*((n, a, None) for n, a in plan.tables.items()),
                                  *((n, a, 'b') for n, a in (pictures or {}).items())]:
            channels = 1 if array.ndim == 2 else array.shape[2]
            tables[name] = (offset, array.shape[0], array.shape[1], channels, kind or ('f' if array.dtype.kind == 'f' else 'u'))
            offset += -(-array.nbytes // 64) * 64
        with self.lock:
            if self.state != 'ready':
                return None
            try:
                segment,reader,pinned,borrow = self._room(offset)
                segment.buf[:width * height * 4] = memoryview(pixels).cast('B')[:width * height * 4]
                for name, array in [*plan.tables.items(), *(pictures or {}).items()]:
                    place = tables[name][0]
                    np.ndarray(array.shape, array.dtype, buffer=segment.buf, offset=place)[...] = array
                self._ask(segment.name, (width, height), plan.passes, tables, (plan.current, plan.size))
                self.rendered += 1
                size=out_width*out_height*4
                if borrow:
                    import weakref
                    data=np.frombuffer(reader,np.uint8,count=size)
                    pinned.set()
                    weakref.finalize(data,pinned.clear)
                    result=memoryview(data)
                else:
                    result=memoryview(reader[:size])
                return result, (out_width, out_height)
            except Exception as error:  # noqa: BLE001 - a lost driver must not stop playback
                self._failed(f'{type(error).__name__}: {error}')
                return None

    def snapshot(self):
        return dict(state=self.state, renderer=self.renderer, error=self.error, failures=self.failures, rendered=self.rendered)


_SHARED = None
_SHARED_LOCK = threading.Lock()


def shared():
    """The app's session (created on first use, closed with the app)."""
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            import atexit
            _SHARED = EffectSession()
            atexit.register(_SHARED.close)
        return _SHARED


def enabled():
    """``TWOBYTEASR_EFFECT_GPU``: 0 draws with the CPU engine, ``software`` uses Windows' software renderer."""
    return sys.platform == 'win32' and os.environ.get('TWOBYTEASR_EFFECT_GPU', '1') != '0'
