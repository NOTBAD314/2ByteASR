"""Device-resident ordinary cuts, plus an owned raster span for authored seams."""

from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

from .cuda_effect_route import Unsupported
from .cut_frames import GUARD, clip_frames, frame_count, snapped_source
from .static_caption_clock import Presentation
from .gpu_caption_layers import INPUT


@dataclass(frozen=True)
class Cut:
    first: int
    last: int
    path: str
    source: int
    grid: Presentation

    def stamp(self, frame):
        sample = self.source + frame - self.first
        if not 0 <= sample < len(self.grid.ticks):
            raise Unsupported('source has no transition handle')
        return self.grid.stamp(sample)


def anchor(previous, first, last, path, media, ahead, grid, rate):
    # Adjacent razor slices with an unchanged source clock must not each
    # judge a picture stamped beside a frame edge on a jittered recording.
    if previous and previous.path == path and previous.last == first:
        source = previous.source + first - previous.first
    else:
        source = grid.on_screen(media, ahead, rate, last-first)
    return Cut(first, last, path, source, grid)


def plan(job):
    from .export_filtergraph import _DEFAULTS, _transform, direct_video_layout
    from .native_frame_windows import _stream_shape
    from .cuda_effect_route import _fixed_disk
    from .mp4_source_ranges import truncation_check

    graph = job.direct_video_graph
    info = job.export_context.get('effect_stream') or {}
    s = job.settings
    if (
        not graph
        or not job.duration_seconds
        or job.ass_path
        or job.preview_url
        or s.encoder != 'h264_nvenc'
        or s.container not in {'mp4', 'mov'}
        or s.pixel_format != 'yuv420p'
        or job.export_context.get('decode_backend') == 'software'
        or (info and not info.get('sliceable'))
        or info.get('shield')
        or (info and (len(info.get('spans', ())) != 1 or not 0 < info['spans'][0][1] - info['spans'][0][0] <= 120))
        or job.export_context.get('native_windows')
        or job.export_context.get('raw_video_input')
        or job.composition_resolved
        or job.edit_segments
        or (info and not info.get('plain_transition'))
    ):
        raise Unsupported('ordinary CUDA plus bounded opaque transition is not applicable')
    layout = direct_video_layout(graph)
    if not layout or layout['layers'] or not layout['base']:
        raise Unsupported('ordinary geometry is not a single opaque base')
    start = Fraction(str(job.start_seconds or 0))
    rate = Fraction(str(s.fps)).limit_denominator(100100)
    count = frame_count(job.duration_seconds, rate)
    w, h = s.width or graph['width'], s.height or graph['height']
    assets = {a['asset_id']: a for a in graph['media_pool']}
    missing = truncation_check(graph, job)
    if rate != 60 or w * h > 1920 * 1080 or w % 2 or h % 2:
        raise Unsupported('device interval route is bounded to even HD output')
    cuts = []
    seen = {}
    loose = set()
    identities = {}
    clocks = {}
    offset = None
    edge = 0
    for clip in layout['base']:
        a, b = clip_frames(clip, start, rate, count, edge)
        if a >= b:
            continue
        if (
            a != edge
            or _transform(clip) != _DEFAULTS
            or float(clip.get('playback_rate', 1)) != 1
            or any(v for k, v in (clip.get('effects') or {}).items() if k not in {'blendMode', 'chromaKey'})
            or (clip.get('effects') or {}).get('blendMode', 'normal') != 'normal'
        ):
            raise Unsupported('gaps, transformed or time-dependent inputs retain the standard path')
        path = assets[clip['asset_id']]['canonical_source']
        shape = seen.get(path)
        if shape is None:
            f = Path(path)
            if f.suffix.lower() not in {'.mp4', '.mov'} or not _fixed_disk(f) or missing(path):
                raise Unsupported('input is not a verified local MP4')
            disk = f.stat()
            shape = _stream_shape(path, disk.st_size, disk.st_mtime_ns, infer_matrix=False, recording=True)
            if (
                not shape
                or shape[:2] != (w, h)
                or not shape[5]
                or shape[4] != rate
                or shape[6] != (1, 1, 1, 1)
                or not shape[7]
            ):
                raise Unsupported('input rate, geometry or BT.709 limited signature differs')
            import numpy as np

            grid = shape[7]
            deviations = grid.ticks * (float(rate) / grid.scale) - np.arange(len(grid.ticks))
            if np.max(np.abs(deviations)) > 0.2:
                raise Unsupported('source samples do not stay in phase with the output rate')
            if np.max(np.abs(deviations)) > float(GUARD*rate):
                loose.add(path)
            seen[path] = shape
            identities[str(f.resolve())] = (disk.st_dev, disk.st_ino, disk.st_size, disk.st_mtime_ns)
        delta = clip['source_in_ms'] - clip['timeline_in_ms']
        media, ahead = snapped_source(clip, assets[clip['asset_id']], start + a / rate, rate, 1)
        if media < 0 or media + Fraction(b - a, 1) / rate > shape[2] + shape[7].delay - Fraction(2, 1) / rate:
            raise Unsupported('source needs held tail frames')
        grid = shape[7]
        if media < grid.delay or grid.mux != 0:
            raise Unsupported('source needs a leading hold or has nonzero mux origin')
        previous = cuts[-1] if cuts and offset == delta and path in loose else None
        cut = anchor(previous, a, b, path, media, ahead, grid, rate)
        offset = delta
        cut.stamp(b)
        cuts.append(cut)
        if clip['id'] in clocks:
            raise Unsupported('ambiguous clip identifier')
        clocks[clip['id']] = cut
        edge = b
    if edge != count:
        raise Unsupported('picture timeline ends before the output clock')
    if info:
        lo, hi = info['spans'][0]
        if not 0 <= lo < hi <= count:
            raise Unsupported('effect outside output clock')
        for cut in cuts:
            if cut.first < hi and cut.last > lo:
                cut.stamp(lo)
                cut.stamp(hi - 1)
    if not info and (len(cuts) < 2 or not any(c.grid.delay for c in cuts)):
        raise Unsupported('keep the existing route for regular unedited media')
    return dict(
        cuts=cuts,
        clocks=clocks,
        count=count,
        width=w,
        height=h,
        rate=rate,
        signature=(1, 1, 1, 1),
        span=info['spans'][0] if info else (count, count),
        identities=identities,
    )


def partitions(spec, workers):
    """Use at most 12 video decoders per worker without splitting the real seam."""
    from .parallel_video_export import frame_partitions
    from .roughcut_windows import MAX_BATCH_INPUTS

    total = spec['count']
    a, b = spec['span']
    edges = {0, total}
    # A nearby cut avoids a second decoder for the same GOP. The painted
    # interval belongs to exactly one encoder, including at a split point.
    boundaries = {c.first for c in spec['cuts'] if 0 < c.first < total and not a < c.first < b}
    if a < b < total:
        boundaries.add(b)
    for _, frame in frame_partitions(Fraction(total) / spec['rate'], spec['rate'], workers)[:-1]:
        if boundaries and total <= 1800:
            near = min(boundaries, key=lambda n: (abs(n - frame), n))
            if abs(near - frame) <= total // (4 * workers):
                frame = near
        edges.add(b if a < frame < b else frame)
    limit = spec.get('decoder_limit', MAX_BATCH_INPUTS)
    for cut in spec['cuts'][limit::limit]:
        edges.add(b if a < cut.first < b else cut.first)
    ordered = sorted(edges)
    return list(zip(ordered, ordered[1:]))


def arguments(job):
    from .native_frame_windows import painter_yuv
    from .static_caption_ffmpeg import tiled_caption_chain
    from .static_caption_timeline import caption_input, caption_section

    spec = job.export_context['transition_cuda']
    w, h, rate = spec['width'], spec['height'], spec['rate']
    first = job.export_context['_static_first']
    end = first + job.export_context['_native_count']
    a, b = spec['span']
    args = [*INPUT[:4], '-copyts']
    nodes = []
    labels = []
    inputs = 0
    planar = bool(spec.get('sparse'))
    convert = 'scale_cuda=format=yuv420p:passthrough=0,' if planar else ''

    def emit(cut, lo, hi):
        nonlocal inputs
        if hi <= lo:
            return
        target = cut.stamp(lo)
        # Seek backward to an indexed keyframe, keeping two frame periods
        # for the previous display sample and recorder tick jitter.
        seek = max(0, target - 2 / rate)
        grid = cut.grid
        pts = int(target * grid.scale)
        stop = int(cut.stamp(hi) * grid.scale)
        label = f'[window{len(labels)}]'
        args.extend(
            [
                *INPUT[4:],
                '-extra_hw_frames',
                '8',
                '-analyzeduration',
                '1',
                '-probesize',
                '32768',
                '-fpsprobesize',
                '0',
                '-noaccurate_seek',
                '-ss',
                f'{float(seek):.9f}',
                '-i',
                cut.path,
            ]
        )
        nodes.append(
            f'[{inputs}:v:0]settb=1/{grid.scale},trim=start_pts={pts}:end_pts={stop},'
            f'settb=1/({rate}),setpts=N,{convert}setsar=1{label}'
        )
        inputs += 1
        labels.append(label)

    paint = max(a, first), min(b, end)

    def raster():
        nonlocal inputs
        lo, hi = paint
        if lo >= hi:
            return
        label = f'[window{len(labels)}]'
        args.extend(
            [
                '-f',
                'rawvideo',
                '-pixel_format',
                'bgra',
                '-video_size',
                f'{w}x{h}',
                '-framerate',
                str(rate),
                '-i',
                'pipe:0',
            ]
        )
        fmt = 'yuv420p' if planar else 'nv12'
        nodes.append(
            f'[{inputs}:v:0]' + painter_yuv(job) + f'format=yuv444p,format={fmt},'
            f'hwupload,trim=end_frame={hi - lo},settb=1/({rate}),setpts=N,setsar=1{label}'
        )
        inputs += 1
        labels.append(label)

    for cut in spec['cuts']:
        emit(cut, max(first, cut.first), min(end, cut.last, a))
    raster()
    for cut in spec['cuts']:
        emit(cut, max(first, cut.first, b), min(end, cut.last))
    graph = ''.join(labels)
    if len(labels) > 1:
        graph += f'concat=n={len(labels)}:v=1:a=0,'
    graph += 'settb=1/(' + str(rate) + '),setpts=N'
    sparse = spec.get('sparse')
    if sparse:
        sparse = caption_section(sparse, first, end - first, rate)
        args += caption_input(sparse)
        graph = tiled_caption_chain(graph, inputs, sparse, spec['signature'], rate, spec['padded'])
    if job.preview_url:
        from .export_preview import STATIC_PREVIEW_SCALE

        fmt = 'yuv420p' if planar else 'nv12'
        # concat may alternate NVDEC and upload pools. hwdownload requires
        # one pool, so normalize only the 2 fps preview branch on device.
        graph += (
            f',split[out][sample];[sample]fps=2:round=up:start_time=0:eof_action=pass,'
            f'scale_cuda=format={fmt}:passthrough=0,'
            f'hwdownload,format={fmt},crop={w}:{h}:0:0,{STATIC_PREVIEW_SCALE}[exportpreview]'
        )
    else:
        graph += '[out]'
    return [
        *args,
        '-filter_complex_threads',
        '2',
        '-filter_complex',
        ';'.join([*nodes, graph]),
        '-map',
        '[out]',
        '-an',
        '-frames:v',
        str(end - first),
    ]


def enabled(job):
    import os

    return os.environ.get('TWOBYTEASR_TRANSITION_CUDA') != '0'


def lanes_that_fit(device, available, required, requested):
    """Three lanes were let in at 5 GiB of card memory and ``required`` (3 GiB) of main memory. The same amount for each lane, below that
    as well; a lane that does not fit after all gives way (``parallel_video_export``)."""
    from .lane_budget import MOST, load_lanes
    gib = 1024**3
    beside = load_lanes(device, requested)
    return min((device.get('free_vram_bytes', 0) - gib//2) // (3*gib//2), (available - gib) * 3 // max(1, required - gib),
               beside if beside < MOST else 6)      # five and six are there for who asks


def attempt(ffmpeg, job, *, progress=None, cancelled=None, trace=None, sparse=None):
    from .gpu_caption_layers import _tools_present, padded, MAX_STATES
    from .parallel_video_export import render_parallel_native, requested_segments, SourceChanged
    from .parallel_export_policy import temporary_space_estimate
    from .export_acceleration import device_observation
    import psutil, shutil
    from .gpu_caption_layers import enabled as captions_enabled
    from .export_run_log import note_export

    if not enabled(job) or (sparse and not captions_enabled(job)):
        return None
    try:
        spec = plan(job)
        # Keep the same source samples if resource checks or a worker fail.
        job.export_context['_sample_clocks'] = spec['clocks']
        if job.export_context.get('effect_stream'):
            job.export_context['effect_stream']['_sample_clocks'] = spec['clocks']
        binary = Path(ffmpeg).resolve()
        if not _tools_present(str(binary), binary.stat().st_mtime_ns):
            raise Unsupported('CUDA graph not available in installed FFmpeg')
        if sparse:
            if not sparse.get('path') or not 0 < sparse.get('scenes', 0) <= MAX_STATES:
                raise Unsupported('unsupported sparse captions')
            spec.update(sparse=sparse, padded=(padded(spec['width']), padded(spec['height'])))
        budget = temporary_space_estimate(job)
        free = shutil.disk_usage(Path(job.output_path).resolve().parent).free
        from .lane_budget import settled
        requested = requested_segments(job)
        device = settled(device_observation, requested)
        room = lanes_that_fit(device, psutil.virtual_memory().available, budget['required_memory_bytes'], requested)
        if free < budget['required_bytes'] or room < 1:
            raise Unsupported('insufficient hardware or workspace headroom')
        lanes = 4 if sparse and spec['count'] >= 7200 else 3
        workers = min(spec['count'], requested or lanes, room)
        if spec['count'] >= 7200:
            # Reduce decoder pools before dropping all the way to two
            # encoders. Keep space for the caption scaler and NVENC output.
            gib = device['free_vram_bytes'] / 1024**3
            workers = min(workers, 4 if gib >= 10 else 3)
            if gib < 2.5 * workers:
                spec['decoder_limit'] = 8 if gib >= 6 else 6
        context = dict(
            job.export_context,
            transition_cuda=spec,
            _roughcut_color=spec['signature'],
            parallel_decision=dict(
                segments=workers, reason='CUDA ordinary windows plus exact authored raster spans'
            ),
        )
        settings = replace(job.settings, width=spec['width'], height=spec['height'])
        ready = replace(job, settings=settings, export_context=context)
        result = render_parallel_native(ffmpeg, ready, progress=progress, cancelled=cancelled, trace=trace)
        workers = context['parallel_decision']['segments']
        job.completion_metadata.update(
            parallel_selection=context['parallel_decision'],
            parallel_segments=workers,
            actual_encoder=settings.encoder,
            actual_rate_control=settings.quality_mode,
        )
        if sparse:
            job.completion_metadata['caption_route'] = dict(
                route='card', static=True, segments=workers, backend='overlay_cuda'
            )
        note_export(
            'transition_cuda_finished',
            dict(span=spec['span'], ordinary=spec['count'] - (spec['span'][1] - spec['span'][0])),
        )
        return result
    except (InterruptedError, SourceChanged):
        raise
    except Exception as error:
        if (cancelled and cancelled()) or job.completion_metadata.get('published_monotonic'):
            raise
        note_export('transition_cuda_fallback', dict(reason=str(error)[:1200]))
        return None
