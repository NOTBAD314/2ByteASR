"""Static Qt PNGs over NVDEC frames. Only compressed packets and sampled previews leave the GPU."""
from bisect import bisect_right
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
import time

from .cuda_effect_route import Lane, Unsupported, pump_frames
from .cuda_driver import Launch, Pointer
from .cuda_drain import DrainTimeout
from .cut_frames import HALF, clip_frames, on_grid
from .export_resources import let_go
from .static_caption_clock import aligned_clock, windows


class StaticLane(Lane):
    """Use the effect encoder's NV12 pool and hold the source until stream sync."""
    painted = None

    def open_decoder(self, halted):
        from .cuda_effect_route import _Decoder
        try:
            spec = self.pump.spec
            self.halted = halted
            self.windows = spec['source_windows']
            # NVENC shares the decoder's hardware context even when a lane
            # starts on black. Never request a fictitious PTS in a gap.
            self.window = next((c for c in self.windows if c.last > self.first and self._direct(c)), None)
            if self.window is None:
                self.window = next(c for c in self.windows if self._direct(c))
            seed = self.first if self.window.first <= self.first < self.window.last else self.window.first
            self.last_stamp = self.window.stamp(seed)
            self.decoder = _Decoder(self.window.path, self.last_stamp, halted)
            self.active_decoder = self.decoder
            if not self._direct(self._window(self.first)):
                # share_frames_context needs a decoder which has returned
                # a real hardware frame before the first synthetic submission.
                self.decoder.at(self.last_stamp)
        except BaseException as error:
            self.failure.append(error)

    def _window(self, index):
        return self.windows[bisect_right(self.windows, index, key=lambda item: item.first)-1]

    @staticmethod
    def _direct(cut):
        return not getattr(cut, 'black', False) and not getattr(cut, 'paint', False)

    def close(self):
        """An error in a sibling lane can interrupt _compose before wait(): every step is taken, whatever fails before it."""
        from contextlib import ExitStack
        active = getattr(self, 'active_decoder', None)
        with ExitStack() as steps:
            steps.callback(super().close)
            if active is not None and active is not self.decoder:
                steps.callback(active.close)
            if self.painted:
                steps.callback(self.painted.close)
                self.painted = None
            if self.stream and (self.prepared is not None or self.calls is not None):
                steps.callback(self.pump.driver.synchronize, self.stream)
            self.active_decoder, self.shape_windows = None, []

    def _png(self, index):
        spans = self.pump.captions['spans']
        pos = bisect_right(spans, index, key=lambda span: span[0]) - 1
        if pos < 0 or index >= spans[pos][1]:
            return 0
        stream = self.pump.captions.get('stream')
        if stream is not None:
            if getattr(self, '_scene', None) != pos:
                # _compose waits for this lane's preceding kernels before the
                # next submission. No sibling lane ever owns this allocation.
                started = time.perf_counter()
                pixels = stream.pixels(spans[pos][2], self.halted)
                if pixels is not None:
                    rectangle, data = pixels
                    if data.nbytes > getattr(self, '_capacity', 0):
                        if getattr(self, '_capacity', 0):
                            self.pump.buffers.release(self._plane)
                        self._plane = self.pump.buffers.alloc(data.nbytes)
                        self._capacity = data.nbytes
                    self.pump.driver.upload(self._plane, data)
                    self.pump.driver.synchronize()
                    for i, value in enumerate(rectangle, 6):
                        self.calls[0].set(i, value)
                self._scene, self._pointer = pos, self._plane if pixels is not None else 0
                self.stats['caption_wait_upload_seconds'] = self.stats.get(
                    'caption_wait_upload_seconds', 0.) + time.perf_counter() - started
            return self._pointer
        return self.pump.caption_memory[spans[pos][2]]

    @staticmethod
    def prepare_assets(pump, halted):
        """Batch the bounded set while NVDEC opens. One barrier before any lane reads it."""
        if pump.captions.get('stream') is not None:
            return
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

    def _decoded_surface(self, window, index):
        stamp = window.stamp(index)
        if window is not self.window:
            # Decode through short forward gaps only on the same media.
            if window.path != self.window.path or not 0 <= stamp - self.last_stamp <= 1:
                from .cuda_effect_route import _Decoder
                if self.active_decoder is not self.decoder:
                    self.active_decoder.close()
                    self.active_decoder = self.decoder
                self.active_decoder = _Decoder(window.path, stamp, self.halted)
            self.window = window
        self.last_stamp = stamp
        frame = self.active_decoder.at(stamp)
        spec = self.pump.spec
        w, h = spec['width'], spec['height']
        if (frame.is_corrupt or frame.pts * frame.time_base != stamp + self.active_decoder.origin or frame.format.name != 'cuda'
                or (frame.width, frame.height) != (w, h) or len(frame.planes) != 2):
            raise ValueError('unexpected NVDEC frame or presentation time')
        self.prepared = frame
        y, uv = frame.planes
        if y.line_size != uv.line_size or y.line_size < w:
            raise ValueError('unexpected NV12 stride')
        return y.buffer_ptr, uv.buffer_ptr, y.line_size

    def _black_surface(self):
        # The raster gate already proved limited-range BT.709. Use black
        # NV12 underneath the usual timed PNGs, never a held decoder frame.
        import numpy as np
        pump = self.pump
        w, h = pump.spec['width'], pump.spec['height']
        if not hasattr(self, '_black_nv12'):
            data = np.full((h*3//2, w), 128, dtype=np.uint8)
            data[:h] = 16
            self._black_nv12 = pump.buffers.upload(data)
            pump.driver.synchronize()
        return self._black_nv12, self._black_nv12 + w*h, w

    def submit_next(self):
        began = time.perf_counter()
        index, pump = self.next, self.pump
        spec = pump.spec
        window = self._window(index)
        if self.painted and self.painted.cut is not window:
            self.painted.close()
            self.painted = None
        # Painted canvases are opaque. Do not decode their source twice.
        if not self._direct(window):
            y, uv, stride = self._black_surface()
        else:
            y, uv, stride = self._decoded_surface(window, index)
            pump.driver.fence(self.stream)      # the decoder may still be writing this picture
            if index == 0 and 'started_monotonic' in spec:
                self.stats['frame_zero_decoded_seconds'] = time.monotonic()-spec['started_monotonic']
        self.stats['decode_wait'] = self.stats.get('decode_wait', 0.) + (time.perf_counter() - began)
        w, h = spec['width'], spec['height']
        if self.calls is None:
            left, top, right, bottom = pump.captions['bounds']
            rgb = Launch(pump.driver, pump.kernels['static_rgba'], w//2, h,
                         (Pointer(0), Pointer(0), stride, w, h, Pointer(0), left, top,
                          right-left, bottom-top, int(spec['color_signature'][1] == 1),
                          Pointer(0), pump.pitch, Pointer(self.bgra), Pointer(0), 0, 0, 0), stream=self.stream)
            chroma = Launch(pump.driver, pump.kernels['static_uv'], w//2, h//2,
                            (Pointer(self.bgra), w, h, Pointer(0), pump.pitch), stream=self.stream)
            self.calls = rgb, chroma
            self.shape_windows = [(*clip_frames(item.clip, spec['start'], spec['rate'], spec['count']), item) for item in self.overlays]
            self.shape_bound = False
        rgb, chroma = self.calls
        out = self.slot()
        rgb.set(0, y)
        rgb.set(1, uv)
        rgb.set(2, stride)
        rgb.set(5, self._png(index))
        rgb.set(11, out)
        texture = None
        if getattr(window, 'paint', False):
            from .static_caption_raster import PaintedLayer
            paint_started = time.perf_counter()
            if not self.painted:
                self.painted = PaintedLayer(self, window)
            texture = self.painted.texture(index)
            self.stats['qt_wait_upload_seconds'] = self.stats.get('qt_wait_upload_seconds', 0.) + (
                time.perf_counter() - paint_started)
        else:
            for first, last, overlay in self.shape_windows:
                if first <= index < last:
                    texture = overlay.texture(on_grid(spec['start'], spec['rate']) + HALF + Fraction(index) / spec['rate'])
                    break
        if texture is not None:
            for i, arg in enumerate(texture):
                rgb.set(14 + i, arg)
            self.shape_bound = True
        elif self.shape_bound:
            rgb.set(14, 0)
            self.shape_bound = False
        rgb.run()
        chroma.set(3, out + pump.pitch*h)
        chroma.run()
        self.pending = index, out
        self.next += 1
        self.stats['compose_seconds'] += time.perf_counter() - began


CAPTIONS_AT_ONCE = 64*1024**2       # beyond this the caption pictures are read one by one instead of all at the start


def capacity(frames, pixels, png_bytes, requested, device, available, found=None):
    """Lanes for this film on this computer. ``found`` receives what each resource allowed, for the log and the export page."""
    from . import export_memory, lane_budget
    memory = (export_memory.decide(pixels, lane_budget.MOST, available)['lanes'] if export_memory.enabled()
              else (available-1024**3)//max(1024**3//2, pixels*128))
    allowed = lane_budget.limits(frames, pixels, png_bytes, requested, device, memory)
    if found is not None:
        found.update(allowed)
    if min(allowed['card'], allowed['memory']) < 1:
        raise Unsupported('memory')
    return min(*allowed.values(), frames)


def plan(job, binary, sparse):
    import psutil
    import shutil
    from .gpu_caption_layers import enabled, CROP_FILTERS
    from .parallel_video_export import requested_segments
    from .parallel_export_policy import temporary_space_estimate
    from .export_acceleration import device_observation
    settings = job.settings
    if not enabled(job) or job.export_context.get('decode_backend') == 'software':
        raise Unsupported('off')
    if (settings.encoder not in CROP_FILTERS or settings.pixel_format != 'yuv420p'
            or settings.container not in ('mp4', 'mov')):
        raise Unsupported('encoder')
    raster = bool(job.composition_resolved and job.export_context.get('raw_video_input'))
    if ((not raster and (job.composition_resolved or job.export_context.get('raw_video_input')))
            or job.video_graph or job.edit_segments or job.preview_url
            or any(job.export_context.get(k) for k in ('effect_stream', 'effects_prepared'))):
        raise Unsupported('geometry')
    if (job.direct_video_graph or {}).get('_out_of_range_video_transition'):
        # This interval used the FFmpeg timeline clock before seam pruning.
        # Do not silently exchange its source-frame selection for the CUDA
        # sample clock until their pixels and seam frames agree.
        raise Unsupported('range_clock')
    if not sparse['spans']:
        raise Unsupported('pictures')
    w, h = settings.width, settings.height
    start = Fraction(str(job.start_seconds or 0))
    rate = Fraction(str(settings.fps)).limit_denominator(100100)
    if raster:
        from .static_caption_raster import raster_windows
        from .export_performance import export_phase
        with export_phase('static_raster_windows'):
            cuts = raster_windows(job, rate)
    else:
        cuts = windows(job, binary, rate)
    first_picture = next(c for c in cuts if StaticLane._direct(c))
    path = first_picture.path
    origins = [(c.first, c.stamp(c.first) - c.first/rate) for c in cuts if StaticLane._direct(c)]
    offset = origins[0][1] - start
    count = cuts[-1].last
    signature = (1, *first_picture.shape[6][1:])
    x,y,right,bottom = sparse['bounds']
    if not (0 <= x < right <= w and 0 <= y < bottom <= h):
        raise Unsupported('pictures')
    picture = 4*(right-x)*(bottom-y)
    if not sparse.get('stream') and picture*sparse['scenes'] > CAPTIONS_AT_ONCE:
        from .static_caption_stream import PictureFiles
        sparse = dict(sparse, stream=PictureFiles(sparse['bounds']))
    # Streaming holds at most one reusable, canvas-bounded allocation per lane.
    png_bytes = picture*(4 if sparse.get('stream') else sparse['scenes'])
    if shutil.disk_usage(Path(job.output_path).parent).free < temporary_space_estimate(job)['required_bytes']:
        raise Unsupported('disk')
    from .export_performance import export_phase
    from .lane_budget import own_contexts, settled
    with export_phase('static_device_observation'):
        device = settled(device_observation, requested_segments(job))
    available = psutil.virtual_memory().available
    from .export_run_log import note_export
    from . import export_memory
    if export_memory.enabled():
        from ..system.memory_budget import memory_status
        # What Windows can still promise may be scarcer than what is free, and an allocation fails on that.
        available = min(available, memory_status().get('commit_available', available))
        note_export('export_memory', export_memory.decide(w*h, requested_segments(job) or 4, available))
    allowed = {}
    workers = capacity(count, w*h, png_bytes, requested_segments(job), device, available, allowed)
    # Avoid redundant context-only decoders on nearly empty timelines.
    workers = min(workers, sum(c.last-c.first for c in cuts if StaticLane._direct(c)))
    if raster:
        intervals = [(c.first, c.last) for c in cuts if c.paint]
        tail = count - cuts[-1].first if cuts[-1].black else 0
        note_export('raster_cuda_plan', dict(frames=count, qt_intervals=intervals, clock='preceding_pts',
                                             black_intervals=[(c.first, c.last) for c in cuts if c.black],
                                             black_tail_frames=tail))
    free = device.get('free_vram_bytes', 0)
    own = own_contexts(workers, w*h, png_bytes, free)
    from . import lane_process
    processes = lane_process.count(settings, workers, w*h, png_bytes, free, available)
    note_export('static_cuda_capacity', dict(workers=workers, allowed=allowed, png_bytes=png_bytes, own_contexts=own, processes=processes,
                free_vram=device.get('free_vram_bytes'), gpu=device.get('gpu_percent'),
                encoder=device.get('encoder_percent'), decoder=device.get('decoder_percent')))
    return dict(width=w, height=h, rate=rate, start=start, offset=offset, count=count,
                path=path, source_windows=cuts, origins=origins, masks=[], color_signature=signature, workers=workers, allowed=allowed, own_contexts=own, processes=processes,
                kernels=('static_rgba','static_uv'), sparse=sparse)


def preview_sample(job, spec):
    """Preview only sampled output surfaces. Never download frames for compositing."""
    import numpy as np
    import av
    from PySide6.QtGui import QImage
    w, h = spec['width'], spec['height']
    from .export_preview import preview_enabled
    observer = job.preview_callback
    if 'started_monotonic' in job.completion_metadata:
        spec['started_monotonic'] = job.completion_metadata['started_monotonic']
    last = -1.
    def sample(index, lane, pointer):
        nonlocal last, observer
        if index == 0 and 'started_monotonic' in job.completion_metadata:
            # pump_frames calls dump after stream synchronization, before
            # submitting the surface to NVENC. No readback is needed.
            job.completion_metadata.update(
                first_frame_seconds=time.monotonic()-job.completion_metadata['started_monotonic'],
                first_frame_basis='synchronized_cuda_output_frame_zero')
        if not observer or lane.first or time.monotonic()-last < .5 or not preview_enabled(job):
            return
        last = time.monotonic()
        from ..playback.video_decode_worker import exact
        try:
            pixels = np.empty((h*3//2, lane.pump.pitch), dtype=np.uint8)
            lane.pump.driver.download(pointer, pixels)
            frame = av.VideoFrame.from_ndarray(pixels[:, :w].copy(), format='nv12')
            frame.colorspace = spec['color_signature'][1]
            scale = min(1., 960 / max(w, h))
            w_out, h_out = (max(2, round(x*scale/2)*2) for x in (w,h))
            bgra = frame.reformat(width=w_out, height=h_out, format='bgra', **exact(frame)).to_ndarray()
            image = QImage(bgra.data, w_out, h_out, bgra.strides[0], QImage.Format.Format_ARGB32).copy()
            observer(image, float(spec['start'] + index/spec['rate'])*1000, '已烧录字幕')
        except Exception as exc:
            from .export_run_log import note_export
            note_export('preview_failed_export_continues', dict(reason=str(exc)))
            observer = None
    return sample


def encode(job, spec, files, cancelled, report):
    sample = preview_sample(job, spec)
    from . import static_caption_lanes
    independent = static_caption_lanes.enabled() and not spec.get('shared_loop')
    spec['left_to_qt'] = []
    pump = static_caption_lanes.pump_frames if independent else pump_frames
    stats = pump(spec, job, spec['sparse'], None, files[0].parent, lanes=len(files),
                       cancelled=cancelled, progress=report, dump=sample,
                       lane_type=StaticLane, segment_files=files)
    stream = spec['sparse'].get('stream')
    if stats is not None and job.completion_metadata.get('first_frame_basis') == 'synchronized_cuda_output_frame_zero':
        stats['frame_zero_composited_seconds'] = job.completion_metadata['first_frame_seconds']
    if stream is not None:
        # Every task, including a sub-frame or intentionally invisible cue,
        # must have passed the full raster checks before a segment can pass.
        stream.finish()
    if stats is not None:
        from . import export_bottleneck
        if spec['left_to_qt']:
            route = job.completion_metadata.setdefault('caption_route', {})
            route['qt_intervals'] = sorted([*route.get('qt_intervals', ()), *spec['left_to_qt']])
        found = export_bottleneck.of_lanes(stats, export_bottleneck.limits(spec.get('allowed') or {}, len(files)))
        if found and job.completion_metadata.get('lane_retries'):
            found['retried'] = len(job.completion_metadata['lane_retries'])
        export_bottleneck.record(job, found)
    return stats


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
        from .export_performance import export_phase
        with export_phase('static_cuda_plan'):
            spec = plan(ready, binary, sparse)
        if pair:
            spec['overlays'] = pair[1]
        workers = spec['workers']
        decision = dict(segments=workers, requested_segments=requested_segments(job),
                        reason='static Qt PNGs on CUDA, exact CFR partitions')
        ready.export_context.update(static_cuda=spec, parallel_decision=decision)
        job.completion_metadata.update(caption_route=dict(route='card', static=True, segments=workers),
                                       parallel_selection=decision, parallel_segments=workers)
        from . import export_bottleneck
        fewer = export_bottleneck.limit_text(export_bottleneck.limits(spec.get('allowed') or {}, workers), workers)
        if progress and fewer:
            progress({'notice': fewer})
        if ready.composition_resolved:
            from .static_caption_lanes import left_to_qt
            intervals = [(c.first, c.last) for c in left_to_qt(spec)]
            job.completion_metadata['caption_route']['qt_intervals'] = intervals
            if progress and intervals:
                progress({'notice': f'静态字幕在显卡上叠加，{len(intervals)} 段画面变换保留原始绘制。'})
        note_export('parallel_selection', decision)
        if sparse.get('stream') is not None:
            from .static_caption_lanes import partitions
            sparse['stream'].start(spec['count'], workers, partitions(spec, workers))
        result = render_parallel_native(binary, ready, progress=progress, cancelled=cancelled, trace=trace)
        if pair:
            job.completion_metadata['effects_route'] = dict(route='cuda')
        job.completion_metadata.update(actual_encoder=encoder, actual_rate_control=settings.quality_mode)
        return result
    except (InterruptedError, SourceChanged, DrainTimeout):
        raise
    except Exception as exc:
        if job.completion_metadata.get('published_monotonic'):
            raise
        if cancelled and cancelled():
            raise InterruptedError('render cancelled') from exc
        let_go(exc)             # the next route runs inside this handler, on a card this one has left
        job.completion_metadata.pop('export_bottleneck', None)      # of a film that was not kept
        if job.composition_resolved:
            from .video_export import composed_stream_feeder, check_raster_sources
            feed = composed_stream_feeder(job)
            check_raster_sources(feed)
            pcm = getattr(feed, 'pcm', None)
            if pcm is not None and pcm.done():
                pcm.result()  # a failed mix is not an encoder failure
        stream = sparse.get('stream')
        if stream is not None and stream.future is not None and stream.future.done():
            stream.finish()  # a missing glyph must fail, never retry as a GPU fault
        reason = exc.code if isinstance(exc, Unsupported) else 'static_failed'
        condition = str(exc).removeprefix('clock: ') if reason == 'clock' else reason
        detail = dict(reason=reason, condition=condition, error=str(exc)[:800])
        job.completion_metadata['static_cuda_failure'] = detail
        note_export('static_cuda_failure', detail)
        if trace:
            trace('static_cuda_failure', detail)
        if not pair and not job.composition_resolved and sparse.get('path') and (reason == 'clock' or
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
