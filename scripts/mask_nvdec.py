"""Bounded NVDEC producer. Timestamps always use the original container clock."""
import queue
import threading
from time import perf_counter


def _windows(anchor, low, high, sign):
    if sign > 0:
        yield anchor, high
    else:
        # Decode each reverse window forward; retain only sampled guide tensors.
        end = anchor + 1
        while end > low:
            start = max(low, end - 4000)
            yield start, end
            end = start


def _samples(container, stream, start, end, stride, manual, stop):
    origin = container.start_time or 0
    tick = float(stream.time_base)*1000
    target = max(0, start)
    # Some FLV indexes land on a later key frame. Never silently skip a prefix.
    for backoff in (0, 2000, 10000, target):
        container.seek(int((max(0, target-backoff)+origin/1000)/tick), stream=stream, backward=True)
        frames = container.decode(stream)
        first = next((f for f in frames if f.pts is not None), None)
        if first is not None and (round(first.pts*tick-origin/1000) <= start or backoff >= target):
            break
    if first is None or (round(first.pts*tick-origin/1000)>start and target>0
                         and first.pts != stream.start_time):
        raise ValueError('no frames at the requested PTS')
    from itertools import chain
    last = None
    count = 0
    for frame in chain((first,), frames):
        if stop.is_set():
            return
        if frame.pts is None:
            raise ValueError('missing PTS')
        stamp = round(frame.pts*tick-origin/1000)
        if stamp < start:
            continue
        if last is not None:
            prev_ms, previous = last
            if stamp <= prev_ms:
                raise ValueError('non-monotonic PTS')
            if count % stride == 0 or prev_ms in manual or stamp >= end:
                yield prev_ms, stamp-prev_ms, previous
            count += 1
        if stamp >= end:
            return
        last = stamp, frame
    if last is not None:
        stamp, frame = last
        yield stamp, max(1, round((frame.duration or 0)*tick or 1000/float(stream.average_rate or 30))), frame


class VideoReader:
    def __init__(self, options):
        self.stop = threading.Event()
        self.queue = queue.Queue(2)
        self.options = options
        self.seconds = 0.
        self.thread = threading.Thread(target=self._produce, name='mask-nvdec', daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=6)
        if self.thread.is_alive():
            raise TimeoutError('NVDEC reader did not stop')

    def _put(self, value):
        while not self.stop.is_set():
            try:
                self.queue.put(value, timeout=.1)
                return
            except queue.Full:
                pass

    def _produce(self):
        try:
            import torch
            import av
            from av.codec.hwaccel import HWAccel
            from mask_motion_cuda import convert
            cfg = self.options
            size = cfg['size']
            torch.cuda.set_device(0)
            cuda = torch.cuda.Stream()
            hw = HWAccel('cuda', allow_software_fallback=False, is_hw_owned=True,
                         options={'current_ctx':'1','primary_ctx':'0'})
            with torch.inference_mode(), torch.cuda.stream(cuda), av.open(
                    cfg['path'], hwaccel=hw, timeout=(4.,4.)) as container:
                stream = container.streams.video[0]
                if (stream.codec_context.pix_fmt not in ('yuv420p','yuvj420p','nv12','cuda')
                        or stream.width%2 or stream.height%2):
                    raise ValueError('unsupported chroma or bit depth')
                context = stream.codec_context
                if context.name not in ('h264','hevc') or float(stream.sample_aspect_ratio or 1) != 1:
                    raise ValueError('unsupported stream')
                pts = set(cfg['manual'])
                stride = cfg['stride']
                reverse = cfg['sign'] < 0
                group = []
                for start,end in _windows(cfg['anchor'],cfg['low'],cfg['high'],cfg['sign']):
                    held = []
                    started = perf_counter()
                    for stamp, duration, frame in _samples(container,stream,start,end,stride,pts,self.stop):
                        if self.stop.is_set():
                            return
                        if (frame.format.name != 'cuda' or len(frame.planes)!=2 or frame.rotation
                                or frame.interlaced_frame or context.profile in ('Main 10','High 10')
                                or frame.colorspace not in (1,2,5,6)):
                            raise ValueError('requires progressive 8-bit NV12')
                        if (frame.width != stream.width or frame.height != stream.height
                                or any(p.line_size < frame.width for p in frame.planes)):
                            raise ValueError('NVDEC format changed')
                        matrix = frame.colorspace if frame.colorspace != 2 else context.colorspace
                        # FFmpeg copies the picture on the default stream; this non-blocking stream has to wait for it.
                        cuda.wait_stream(torch.cuda.default_stream())
                        rgb = convert(frame, size, matrix, (frame.color_range or context.color_range)==2)
                        # Never allow a hardware surface to be recycled while CUDA reads it.
                        cuda.synchronize()
                        item = stamp, duration, rgb
                        if reverse:
                            held.append(item)
                            if len(held)>150:
                                raise ValueError('reverse frame buffer full')
                        else:
                            group.append(item)
                            if len(group) == 20:
                                self.seconds += perf_counter()-started
                                self._put(group)
                                group = []
                                started = perf_counter()
                    self.seconds += perf_counter()-started
                    for item in reversed(held):
                        group.append(item)
                        if len(group)==20:
                            self._put(group)
                            group = []
                if group:
                    self._put(group)
            self._put(None)
        except Exception as exc:
            self._put(exc)

    def read(self):
        batch = self.queue.get(timeout=12)
        if isinstance(batch, Exception):
            raise batch
        if batch:
            import torch
            for _, _, rgb in batch:
                rgb.record_stream(torch.cuda.current_stream())
        return batch
