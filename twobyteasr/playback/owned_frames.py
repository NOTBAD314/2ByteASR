"""Optional Windows source renderer using a pinned local libmpv, never a second player.

The actor marks seek/load commands in-band. Only the corresponding restart
can publish. The child writes the back slot, then checks the current request
again before swapping. Its previous slot stays valid for WM_PAINT.
"""
import ctypes as c
import hashlib
import mmap
import os
from pathlib import Path
import struct
import sys
import threading
import uuid

HEADER = 4096
W, H = 1920, 1080
CAP = W * H * 4
SIZE = HEADER + 2 * CAP
DLL_HASH = '44af8b7f5ff45cf50db49b9866fe9238e84c4d935122576c4c6f7ce859226e8a'


def enabled():
    return (sys.platform == 'win32' and not getattr(sys, 'frozen', False)
            and os.getenv('TWOBYTE_OWNED_PREVIEW') == '1'
            and os.getenv('TWOBYTE_OWNED_PREVIEW_CHILD') == '1'
            and bool(os.getenv('TWOBYTE_PREVIEW_DLL')) and c.sizeof(c.c_void_p) == 8)


class Frames:
    def __init__(self):
        self.name = 'Local\\StudioFrame-' + uuid.uuid4().hex
        self.data = mmap.mmap(-1, SIZE, tagname=self.name)
        self.epoch = 0
        self._lock = threading.Lock()

    def command(self, args, log):
        return [sys._base_executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                self.name, str(log or ''), *args[1:]]

    def begin(self):
        with self._lock:
            if self.data.closed:
                raise RuntimeError("Preview frame mapping has been retired")
            self.epoch += 1
            struct.pack_into('<Q', self.data, 48, self.epoch)
            struct.pack_into('<Q', self.data, 80, 0)
            return self.epoch

    @staticmethod
    def cut_point(page, painted):
        # A running project clock can lead the last Qt position signal.
        # Sample at input, never extrapolate a seek, a hold or a source clock.
        canvas = page.video
        clock = getattr(canvas, '_playback_clock', None)
        mode = getattr(page, '_playback_mode', '')
        if (mode not in ('cut_preview', 'multitrack', 'mapped')
                or not clock or canvas._paused or clock.exact_seek_pending
                or clock.waiting_for_video or not canvas.playback_intended):
            return painted
        now = int(clock.precise_presentation_ms())
        if mode == 'mapped':
            from ..timeline.studio_sequence_mapper import source_to_timeline
            from ..timeline.studio_edit_sequence import sequence_of
            piece = page._mapped_sequence_segment()
            if piece is None or not piece.source_in_ms <= now < piece.source_out_ms:
                return painted
            point = source_to_timeline(sequence_of(page.project), now, segment=piece)
            if point is None:
                return painted
            now = point.timeline_ms
        return page.timeline._bounded_time_ms(now)

    def retain(self, held):
        with self._lock:
            if not self.data.closed:
                struct.pack_into('<Q', self.data, 80, int(held))

    def close(self):
        # The renderer may still have a named view while exiting. Do not
        # permit an old callback to clear its hold after we detach.
        with self._lock:
            if not self.data.closed:
                struct.pack_into('<Q', self.data, 80, 1)
                self.data.close()


class Gate:
    """No stale restart or cancelled seek is allowed to release another edit."""
    def __init__(self):
        self.marker = 0
        self.pending = None
        self.current = -1

    def event(self, kind):
        if kind in (6, 20):  # START_FILE, SEEK
            self.pending = self.marker
            self.current = -1
        elif kind == 21 and self.pending is not None:  # PLAYBACK_RESTART
            self.current, self.pending = self.pending, None

    def allowed(self, request, held):
        return not held and self.current == request == self.marker and self.current > 0


class Event(c.Structure):
    _fields_ = [('kind', c.c_int), ('error', c.c_int), ('token', c.c_uint64), ('data', c.c_void_p)]


class ClientMessage(c.Structure):
    _fields_ = [('count', c.c_int), ('args', c.POINTER(c.c_char_p))]


class Param(c.Structure):
    _fields_ = [('kind', c.c_int), ('data', c.c_void_p)]


def run(name, log, args):
    dll = Path(os.environ['TWOBYTE_PREVIEW_DLL']).resolve(strict=True)
    if hashlib.sha256(dll.read_bytes()).hexdigest() != DLL_HASH:
        raise ValueError('unverified libmpv build')
    lib = c.CDLL(str(dll), winmode=0x800)
    buf = mmap.mmap(-1, SIZE, tagname=name)
    V, I, S = c.c_void_p, c.c_int, c.c_char_p
    def fn(key, result, *params):
        f = getattr(lib, 'mpv_' + key)
        f.restype, f.argtypes = result, params
        return f
    err = fn('error_string', S, I)
    def check(code):
        if code < 0:
            raise RuntimeError(code, err(code))
    handle = fn('create', V)()
    if not handle:
        raise RuntimeError('mpv_create')
    opt = fn('set_option_string', I, V, S, S)
    wait = fn('wait_event', c.POINTER(Event), V, c.c_double)
    update = fn('render_context_update', c.c_uint64, V)
    draw = fn('render_context_render', I, V, c.POINTER(Param))
    ctx = V()
    try:
        child = None
        sys.path.insert(0, str(Path(__file__).parent))
        from owned_window import PreviewChild
        child = PreviewChild(int(next(a[6:] for a in args if a.startswith('--wid='))))
        for raw in args:
            key, _, value = raw[2:].partition('=')
            if key.startswith(('gpu-', 'd3d11-')) or key in (
                    'wid','vo','hwdec','force-window','no-config','log-file','msg-level'):
                continue
            if key == 'hr-seek-demuxer-offset' and os.getenv('TWOBYTE_LAB_NO_PREROLL')=='1':
                value = '0'
            if key == 'script':
                key = 'scripts'
            code = opt(handle, key.encode(), (value or 'yes').encode())
            if code < 0:
                raise RuntimeError(key, code, err(code))
        for key, value in {'config':'no','load-scripts':'no','vo':'libmpv','hwdec':'no',
                           'ao':'null','force-window':'no','vd-lavc-threads':'4'}.items():
            check(opt(handle, key.encode(), value.encode()))
        check(fn('initialize', I, V)(handle))
        typ = c.create_string_buffer(b'sw')
        params = (Param*2)((1, c.addressof(typ)), (0, None))
        check(fn('render_context_create', I, c.POINTER(V), V, c.POINTER(Param))(c.byref(ctx), handle, params))
        fmt = c.create_string_buffer(b'bgr0')
        base = c.addressof(c.c_char.from_buffer(buf))
        gate = Gate()
        serial = 0
        import time
        trace = open(log+'.frames','w',buffering=1) if log and os.getenv('TWOBYTE_TRACE_FRAMES')=='1' else None
        dims = None
        while True:
            observed = wait(handle, .001).contents
            event = observed.kind
            if event == 16:
                msg = c.cast(observed.data, c.POINTER(ClientMessage)).contents
                if msg.count == 2 and msg.args[0] == b'studio-frame-epoch':
                    if msg.args[1].isdigit() and len(msg.args[1]) <= 20:
                        gate.marker = int(msg.args[1])
            if event == 1:
                return
            request = struct.unpack_from('<Q', buf, 48)[0]
            if trace and event in (6,7,8,16,20,21):
                print(time.perf_counter(),event,request,gate.current,serial,file=trace)
            gate.event(event)
            dw, dh = child.pump()
            factor = max(dw/W, dh/H, 1.)
            w = min(W, max(16, ((int(dw/factor)+15)//16)*16))
            h = min(H, max(2,round(dh*w/dw)))
            if not 0 < w <= W or not 0 < h <= H:
                raise ValueError('invalid surface bounds')
            changed = update(ctx) & 1
            if not changed and dims == (w,h) and event != 21:
                continue
            dims = w, h
            size, stride = (I*2)(w,h), c.c_size_t(w*4)
            dest = base + HEADER + ((serial+1)&1)*CAP
            params = (Param*5)((17,c.addressof(size)),(18,c.addressof(fmt)),
                               (19,c.addressof(stride)),(20,dest),(0,None))
            check(draw(ctx, params))
            request = struct.unpack_from('<Q', buf, 48)[0]
            if not gate.allowed(request, struct.unpack_from('<Q', buf, 80)[0]):
                continue
            child.publish(dest, w, h)
            current = gate.current
            serial += 1
            if trace:
                print(time.perf_counter(),'show',current,w,h,serial,file=trace)
            struct.pack_into('<QII',buf,8,current,w,h)
            struct.pack_into('<Q',buf,0,serial)
    finally:
        if child:
            child.close()
        if ctx:
            fn('render_context_free', None, V)(ctx)
        fn('terminate_destroy', None, V)(handle)
        buf.close()


if __name__ == '__main__':
    try:
        run(sys.argv[1], sys.argv[2], sys.argv[3:])
    except Exception:
        import traceback
        if sys.argv[2]:
            Path(sys.argv[2]+'.renderer').write_text(traceback.format_exc(), encoding='utf8')
        raise
