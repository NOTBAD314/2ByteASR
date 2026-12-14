"""Static Qt PNGs over NVDEC frames. Only compressed packets and sampled previews leave the GPU."""
from bisect import bisect_right
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import math
import time

from .cuda_effect_route import Lane, Unsupported, pump_frames
from .cuda_driver import Launch, Pointer


class StaticLane(Lane):
    """Use the effect encoder's NV12 pool and hold the source until stream sync."""

    def open_decoder(self, halted):
        from .cuda_effect_route import _Decoder
        try:
            spec = self.pump.spec
            self.origin = spec['start'] + spec['offset']
            self.decoder = _Decoder(spec['path'], self.origin + self.first / spec['rate'], halted)
        except BaseException as error:
            self.failure.append(error)

    def close(self):
        # An error in a sibling lane can interrupt _compose before wait().
        try:
            if self.stream and self.prepared is not None:
                self.pump.driver.synchronize(self.stream)
        finally:
            super().close()

    def _png(self, index):
        import numpy as np
        from PIL import Image
        spans = self.pump.captions['spans']
        pos = bisect_right(spans, index, key=lambda span: span[0]) - 1
        if pos < 0 or index >= spans[pos][1]:
            return 0
        path = spans[pos][2]
        cache = self.pump.caption_memory
        if path not in cache:
            with Image.open(path) as image:
                x, y, right, bottom = self.pump.captions['bounds']
                if image.size != (right-x, bottom-y):
                    raise ValueError('invalid caption dimensions')
                pointer = self.pump.buffers.upload(np.asarray(image.convert('RGBA')))
                # Pageable host copies can return after staging, before the
                # default stream has filled the device buffer. Non-blocking
                # lane streams must not see it until that copy is complete.
                self.pump.driver.synchronize()
                cache[path] = pointer
        return cache[path]

    def submit_next(self):
        began = time.perf_counter()
        index, pump = self.next, self.pump
        spec = pump.spec
        stamp = self.origin + index / spec['rate']
        frame = self.decoder.at(stamp)
        w, h = spec['width'], spec['height']
        if (frame.pts * frame.time_base != stamp or frame.format.name != 'cuda'
                or (frame.width, frame.height) != (w, h) or len(frame.planes) != 2):
            raise ValueError('unexpected NVDEC frame or presentation time')
        self.prepared = frame
        y, uv = frame.planes
        if y.line_size != uv.line_size or y.line_size < w:
            raise ValueError('unexpected NV12 stride')
        if self.calls is None:
            left, top, right, bottom = pump.captions['bounds']
            rgb = Launch(pump.driver, pump.kernels['static_rgba'], w//2, h,
                         (Pointer(0), Pointer(0), y.line_size, w, h, Pointer(0), left, top,
                          right-left, bottom-top, int(spec['color_signature'][1] == 1),
                          Pointer(0), pump.pitch, Pointer(self.bgra)), stream=self.stream)
            chroma = Launch(pump.driver, pump.kernels['static_uv'], w//2, h//2,
                            (Pointer(self.bgra), w, h, Pointer(0), pump.pitch), stream=self.stream)
            self.calls = rgb, chroma
        rgb, chroma = self.calls
        out = self.slot()
        rgb.set(0, y.buffer_ptr)
        rgb.set(1, uv.buffer_ptr)
        rgb.set(2, y.line_size)
        rgb.set(5, self._png(index))
        rgb.set(11, out)
        rgb.run()
        chroma.set(3, out + pump.pitch*h)
        chroma.run()
        self.pending = index, out
        self.next += 1
        self.stats['compose_seconds'] += time.perf_counter() - began


def capacity(frames, pixels, png_bytes, requested, device, available):
    """Reserve device space for PNGs, decoder surfaces and each NVENC pool."""
    gib = 1024**3
    budget = device.get('free_vram_bytes', 0) - png_bytes - gib//2
    slots = min(4, budget // max(gib//2, pixels*256), (available-gib)//max(gib//2, pixels*128))
    if slots < 1:
        raise Unsupported('memory')
    busy = (device.get('encoder_percent', 100) >= 75 or device.get('decoder_percent', 100) >= 85
            or device.get('gpu_percent', 100) >= 90)
    # 3600 frames (5070 Ti): 2/3/4 sessions took 3.80/4.55/4.14 s including startup.
    desired = requested or (2 if frames >= 1200 else 1)
    return min(1 if busy else slots, desired, frames)


def plan(job, binary, sparse):
    import psutil
    import shutil
    from .gpu_caption_layers import enabled, MAX_STATES, CROP_FILTERS
    from .native_frame_windows import candidate, _stream_shape
    from .parallel_video_export import requested_segments
    from .parallel_export_policy import temporary_space_estimate
    from .export_acceleration import device_observation
    settings = job.settings
    if not enabled(job) or job.export_context.get('decode_backend') == 'software':
        raise Unsupported('off')
    if (settings.encoder not in CROP_FILTERS or settings.pixel_format != 'yuv420p'
            or settings.container not in ('mp4', 'mov')):
        raise Unsupported('encoder')
    if (job.composition_resolved or job.video_graph or job.edit_segments or job.preview_url
            or any(job.export_context.get(k) for k in ('raw_video_input', 'effect_stream', 'effects_prepared'))):
        raise Unsupported('geometry')
    if not sparse['spans'] or sparse['scenes'] > MAX_STATES:
        raise Unsupported('pictures')
    w, h = settings.width, settings.height
    start = Fraction(str(job.start_seconds or 0))
    duration = Fraction(str(job.duration_seconds))
    rate = Fraction(str(settings.fps)).limit_denominator(100100)
    offset = Fraction(0)
    path = Path(job.media_path).resolve()
    if job.direct_video_graph:
        clips = [c for track in job.direct_video_graph['video_tracks'] for c in track['clips']]
        if len(clips) != 1 or not clips[0].get('enabled', True):
            raise Unsupported('cut')
        spec = candidate(job, job.direct_video_graph, binary)
        if (not spec or 'windows' in spec or spec.get('geometry') or spec.get('mask')
                or spec.get('shader_gpu') or spec.get('static_grade')):
            raise Unsupported('geometry')
        path, offset = Path(spec['path']), spec['offset']
    from .cuda_effect_route import _fixed_disk
    if path.suffix.lower() not in ('.mp4', '.mov') or not _fixed_disk(path):
        raise Unsupported('source')
    stat = path.stat()
    # Unlike the playback renderer, swscale uses 601 for untagged input
    # and leaves the output matrix unspecified. Do not infer 709 from height.
    shape = _stream_shape(str(path), stat.st_size, stat.st_mtime_ns, infer_matrix=False)
    if (not shape or shape[:2] != (w, h) or shape[4] != rate or not shape[5]
            or w%2 or h%2 or max(w,h)>4096 or ((start+offset)*rate).denominator != 1
            or start+offset < 0 or start+offset+duration > shape[2]):
        raise Unsupported('clock')
    signature = (1, *shape[6][1:])
    if signature[1] not in (1,2,5,6) or signature[3] not in (1,2,5,6,13):
        raise Unsupported('source')
    x,y,right,bottom = sparse['bounds']
    png_bytes = 4*(right-x)*(bottom-y)*sparse['scenes']
    if png_bytes > 768*1024**2 or not (0 <= x < right <= w and 0 <= y < bottom <= h):
        raise Unsupported('pictures')
    if shutil.disk_usage(Path(job.output_path).parent).free < temporary_space_estimate(job)['required_bytes']:
        raise Unsupported('disk')
    count = math.ceil(duration*rate)
    workers = capacity(count, w*h, png_bytes, requested_segments(job),
                       device_observation(), psutil.virtual_memory().available)
    return dict(width=w, height=h, rate=rate, start=start, offset=offset, count=count,
                path=str(path), masks=[], color_signature=signature, workers=workers,
                kernels=('static_rgba','static_uv'), sparse=sparse)


def encode(job, spec, files, cancelled, report):
    """Preview only sampled output surfaces. Never download frames for compositing."""
    import numpy as np
    import av
    from PySide6.QtGui import QImage
    w, h = spec['width'], spec['height']
    observer = job.preview_callback
    last = -1.
    def sample(index, lane, pointer):
        nonlocal last, observer
        if not observer or lane.first or time.monotonic()-last < .25:
            return
        last = time.monotonic()
        try:
            pixels = np.empty((h*3//2, lane.pump.pitch), dtype=np.uint8)
            lane.pump.driver.download(pointer, pixels)
            frame = av.VideoFrame.from_ndarray(pixels[:, :w].copy(), format='nv12')
            frame.colorspace = spec['color_signature'][1]
            bgra = frame.to_ndarray(format='bgra')
            image = QImage(bgra.data, w, h, bgra.strides[0], QImage.Format.Format_ARGB32).copy()
            observer(image, float(spec['start'] + index/spec['rate'])*1000, '已烧录字幕')
        except Exception as exc:
            from .export_run_log import note_export
            note_export('preview_failed_export_continues', dict(reason=str(exc)))
            observer = None
    return pump_frames(spec, job, spec['sparse'], None, files[0].parent, lanes=len(files),
                       cancelled=cancelled, progress=report, dump=sample if observer else None,
                       lane_type=StaticLane, segment_files=files)


def attempt(job, binary, sparse, encoder, width, height, fps, duration, progress, cancelled, trace):
    from .export_run_log import note_export
    from .parallel_video_export import render_parallel_native, requested_segments
    from .export_acceleration import advanced_selection
    settings = replace(job.settings, width=width, height=height, fps=fps, encoder=encoder)
    # The bundled CLI defaults to H.264 High. PyAV's NVENC defaults to Main.
    if encoder == 'h264_nvenc' and not settings.profile:
        settings.profile = 'high'
    if job.direct_video_graph and settings.audio_codec == 'copy':
        settings.audio_codec = 'aac'  # the static graph mixes, even on a copy request
    ready = replace(job, settings=settings, duration_seconds=duration, export_context=dict(job.export_context))
    try:
        spec = plan(ready, binary, sparse)
        workers = spec['workers']
        decision = dict(segments=workers, requested_segments=requested_segments(job),
                        reason='static Qt PNGs on CUDA, exact CFR partitions')
        ready.export_context.update(static_cuda=spec, parallel_decision=decision)
        job.completion_metadata.update(caption_route=dict(route='card', static=True, segments=workers),
                                       parallel_selection=decision, parallel_segments=workers)
        note_export('parallel_selection', decision)
        return render_parallel_native(binary, ready, progress=progress, cancelled=cancelled, trace=trace)
    except InterruptedError:
        raise
    except Exception as exc:
        if job.completion_metadata.get('published_monotonic'):
            raise
        if cancelled and cancelled():
            raise InterruptedError('render cancelled') from exc
        reason = exc.code if isinstance(exc, Unsupported) else 'static_failed'
        detail = dict(reason=reason, error=str(exc)[:800])
        note_export('static_cuda_failure', detail)
        if trace:
            trace('static_cuda_failure', detail)
        if progress and reason == 'static_failed':
            progress({'notice': '显卡合成静态字幕失败，已改用原路线重新压制。', 'fallback': '1'})
        advanced_selection(job)
        job.completion_metadata['caption_route'] = dict(route='cpu', reason=reason)
        return None
