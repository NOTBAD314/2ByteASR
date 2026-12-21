"""Static Qt PNGs over NVDEC frames. Only compressed packets and sampled previews leave the GPU."""
from bisect import bisect_right
from math import ceil
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import time

from .cuda_effect_route import Lane, Unsupported, pump_frames
from .cuda_driver import Launch, Pointer
from .static_caption_clock import aligned_clock, windows


class StaticLane(Lane):
    """Use the effect encoder's NV12 pool and hold the source until stream sync."""

    def open_decoder(self, halted):
        from .cuda_effect_route import _Decoder
        try:
            spec = self.pump.spec
            self.halted = halted
            self.windows = spec['source_windows']
            self.window = self._window(self.first)
            self.decoder = _Decoder(self.window.path, self.window.stamp(self.first), halted)
            self.active_decoder = self.decoder
        except BaseException as error:
            self.failure.append(error)

    def _window(self, index):
        return self.windows[bisect_right(self.windows, index, key=lambda item: item.first)-1]

    def close(self):
        # An error in a sibling lane can interrupt _compose before wait().
        try:
            if self.stream and self.prepared is not None:
                self.pump.driver.synchronize(self.stream)
        finally:
            active = getattr(self, 'active_decoder', None)
            try:
                if active and active is not self.decoder:
                    active.close()
            finally:
                super().close()

    def _png(self, index):
        spans = self.pump.captions['spans']
        pos = bisect_right(spans, index, key=lambda span: span[0]) - 1
        if pos < 0 or index >= spans[pos][1]:
            return 0
        return self.pump.caption_memory[spans[pos][2]]

    @staticmethod
    def prepare_assets(pump, halted):
        """Batch the bounded set while NVDEC opens. One barrier before any lane reads it."""
        import numpy as np
        from PIL import Image
        x, y, right, bottom = pump.captions['bounds']
        for _, _, path in pump.captions['spans']:
            if halted():
                raise InterruptedError('render cancelled')
            if path in pump.caption_memory:
                continue
            with Image.open(path) as image:
                if image.size != (right-x, bottom-y):
                    raise ValueError('invalid caption dimensions')
                pump.caption_memory[path] = pump.buffers.upload(np.asarray(image.convert('RGBA')))
        pump.driver.synchronize()

    def submit_next(self):
        began = time.perf_counter()
        index, pump = self.next, self.pump
        spec = pump.spec
        window = self._window(index)
        stamp = window.stamp(index)
        if window is not self.window:
            # Decode through short forward gaps only on the same media.
            if (window.path != self.window.path or
                    not 0 < stamp - self.window.stamp(index-1) <= 1):
                from .cuda_effect_route import _Decoder
                if self.active_decoder is not self.decoder:
                    self.active_decoder.close()
                    self.active_decoder = self.decoder
                self.active_decoder = _Decoder(window.path, stamp, self.halted)
            self.window = window
        frame = self.active_decoder.at(stamp)
        w, h = spec['width'], spec['height']
        if (frame.pts * frame.time_base != stamp + self.active_decoder.origin or frame.format.name != 'cuda'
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
                          Pointer(0), pump.pitch, Pointer(self.bgra), Pointer(0), 0, 0, 0), stream=self.stream)
            chroma = Launch(pump.driver, pump.kernels['static_uv'], w//2, h//2,
                            (Pointer(self.bgra), w, h, Pointer(0), pump.pitch), stream=self.stream)
            self.calls = rgb, chroma
            self.shape_windows = [(ceil((Fraction(item.clip['timeline_in_ms'], 1000) - spec['start'])*spec['rate']),
                                   ceil((Fraction(item.clip['timeline_out_ms'], 1000) - spec['start'])*spec['rate']), item)
                                  for item in self.overlays]
            self.shape_bound = False
        rgb, chroma = self.calls
        out = self.slot()
        rgb.set(0, y.buffer_ptr)
        rgb.set(1, uv.buffer_ptr)
        rgb.set(2, y.line_size)
        rgb.set(5, self._png(index))
        rgb.set(11, out)
        for first, last, overlay in self.shape_windows:
            if first <= index < last:
                clock = spec['start'] + Fraction(index) / spec['rate']
                for i, arg in enumerate(overlay.texture(clock)):
                    rgb.set(14 + i, arg)
                self.shape_bound = True
                break
        else:
            if self.shape_bound:
                rgb.set(14, 0)
                self.shape_bound = False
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
    # 48 NV12 outputs plus decoder surfaces, scratch and driver headroom.
    # Keep the larger reserve on automatic jobs.
    surface_bytes = 192 if requested and pixels >= 3840*2160 else 256
    slots = min(4, budget // max(gib//2, pixels*surface_bytes), (available-gib)//max(gib//2, pixels*128))
    if slots < 1:
        raise Unsupported('memory')
    busy = (device.get('encoder_percent', 100) >= 75 or device.get('decoder_percent', 100) >= 85
            or (not requested and device.get('gpu_percent', 100) >= 90))
    # Use four sessions only on long HD jobs with a large free pool.
    long_hd = frames >= 54000 and pixels <= 1920*1080 and budget >= 8*gib
    desired = requested or (4 if long_hd else 2 if frames >= 1200 else 1)
    return min(1 if busy else slots, desired, frames)


def plan(job, binary, sparse):
    import psutil
    import shutil
    from .gpu_caption_layers import enabled, MAX_STATES, CROP_FILTERS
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
    if (job.direct_video_graph or {}).get('_out_of_range_video_transition'):
        # This interval used the FFmpeg timeline clock before seam pruning.
        # Do not silently exchange its source-frame selection for the CUDA
        # nearest-sample clock until their pixels and seam frames agree.
        raise Unsupported('range_clock')
    if not sparse['spans'] or sparse['scenes'] > MAX_STATES:
        raise Unsupported('pictures')
    w, h = settings.width, settings.height
    start = Fraction(str(job.start_seconds or 0))
    rate = Fraction(str(settings.fps)).limit_denominator(100100)
    cuts = windows(job, binary, rate)
    path = cuts[0].path
    origins = [(c.first, c.stamp(c.first) - c.first/rate) for c in cuts]
    offset = origins[0][1] - start
    count = cuts[-1].last
    signature = (1, *cuts[0].shape[6][1:])
    x,y,right,bottom = sparse['bounds']
    png_bytes = 4*(right-x)*(bottom-y)*sparse['scenes']
    if png_bytes > 768*1024**2 or not (0 <= x < right <= w and 0 <= y < bottom <= h):
        raise Unsupported('pictures')
    if shutil.disk_usage(Path(job.output_path).parent).free < temporary_space_estimate(job)['required_bytes']:
        raise Unsupported('disk')
    device = device_observation()
    workers = capacity(count, w*h, png_bytes, requested_segments(job),
                       device, psutil.virtual_memory().available)
    from .export_run_log import note_export
    note_export('static_cuda_capacity', dict(workers=workers, png_bytes=png_bytes,
                free_vram=device.get('free_vram_bytes'), gpu=device.get('gpu_percent'),
                encoder=device.get('encoder_percent'), decoder=device.get('decoder_percent')))
    return dict(width=w, height=h, rate=rate, start=start, offset=offset, count=count,
                path=path, source_windows=cuts, origins=origins, masks=[], color_signature=signature, workers=workers,
                kernels=('static_rgba','static_uv'), sparse=sparse)


def encode(job, spec, files, cancelled, report):
    """Preview only sampled output surfaces. Never download frames for compositing."""
    import numpy as np
    import av
    from PySide6.QtGui import QImage
    w, h = spec['width'], spec['height']
    from .export_preview import preview_enabled
    observer = job.preview_callback
    last = -1.
    def sample(index, lane, pointer):
        nonlocal last, observer
        if not observer or lane.first or time.monotonic()-last < .5 or not preview_enabled(job):
            return
        last = time.monotonic()
        try:
            pixels = np.empty((h*3//2, lane.pump.pitch), dtype=np.uint8)
            lane.pump.driver.download(pointer, pixels)
            frame = av.VideoFrame.from_ndarray(pixels[:, :w].copy(), format='nv12')
            frame.colorspace = spec['color_signature'][1]
            scale = min(1., 960 / max(w, h))
            w_out, h_out = (max(2, round(x*scale/2)*2) for x in (w,h))
            bgra = frame.reformat(width=w_out, height=h_out, format='bgra').to_ndarray()
            image = QImage(bgra.data, w_out, h_out, bgra.strides[0], QImage.Format.Format_ARGB32).copy()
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
    from .parallel_video_export import SourceChanged, render_parallel_native, requested_segments
    from .export_acceleration import advanced_selection
    settings = replace(job.settings, width=width, height=height, fps=fps, encoder=encoder)
    # The bundled CLI defaults to H.264 High. PyAV's NVENC defaults to Main.
    if encoder == 'h264_nvenc' and not settings.profile:
        settings.profile = 'high'
    if job.direct_video_graph and settings.audio_codec == 'copy':
        settings.audio_codec = 'aac'  # the static graph mixes, even on a copy request
    ready = replace(job, settings=settings, duration_seconds=duration, export_context=dict(job.export_context))
    try:
        pair = (ready.export_context.get('effect_stream') or {}).get('shape_stack')
        if pair and ready.direct_video_graph:
            # A full-duration raster window leaves no tracks in the clean graph.
            # Reinstate only the original base for the exact-clock CUDA planner.
            tracks = [dict(id='base', clips=[pair[0]])]
            ready = replace(ready, direct_video_graph=dict(ready.direct_video_graph, video_tracks=tracks))
            ready.export_context.pop('effects_prepared', None)
            ready.export_context.pop('effect_stream', None)
        spec = plan(ready, binary, sparse)
        if pair:
            spec['overlays'] = pair[1]
        workers = spec['workers']
        decision = dict(segments=workers, requested_segments=requested_segments(job),
                        reason='static Qt PNGs on CUDA, exact CFR partitions')
        ready.export_context.update(static_cuda=spec, parallel_decision=decision)
        job.completion_metadata.update(caption_route=dict(route='card', static=True, segments=workers),
                                       parallel_selection=decision, parallel_segments=workers)
        note_export('parallel_selection', decision)
        result = render_parallel_native(binary, ready, progress=progress, cancelled=cancelled, trace=trace)
        if pair:
            job.completion_metadata['effects_route'] = dict(route='cuda')
        job.completion_metadata.update(actual_encoder=encoder, actual_rate_control=settings.quality_mode)
        return result
    except (InterruptedError, SourceChanged):
        raise
    except Exception as exc:
        if job.completion_metadata.get('published_monotonic'):
            raise
        if cancelled and cancelled():
            raise InterruptedError('render cancelled') from exc
        reason = exc.code if isinstance(exc, Unsupported) else 'static_failed'
        condition = str(exc).removeprefix('clock: ') if reason == 'clock' else reason
        detail = dict(reason=reason, condition=condition, error=str(exc)[:800])
        job.completion_metadata['static_cuda_failure'] = detail
        note_export('static_cuda_failure', detail)
        if trace:
            trace('static_cuda_failure', detail)
        if not pair and sparse.get('path') and (reason == 'clock' or
                (reason == 'static_failed' and ready.export_context.get('static_cuda'))):
            ready.export_context.pop('static_cuda', None)
            job.completion_metadata.pop('static_ffmpeg_failure', None)
            from .static_caption_ffmpeg import attempt as ffmpeg_cuda
            result = ffmpeg_cuda(ready, binary, sparse, progress, cancelled, trace)
            if result is not None:
                return result
            condition = job.completion_metadata.get('static_ffmpeg_failure', {}).get('condition', condition)
        if progress and condition == 'static_failed':
            progress({'notice': '显卡合成静态字幕失败，已改用原路线重新压制。', 'fallback': '1'})
        advanced_selection(job)
        job.completion_metadata['caption_route'] = dict(route='cpu', reason=condition)
        return None
