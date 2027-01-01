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


RATES = frozenset((Fraction(24000, 1001), Fraction(30000, 1001), Fraction(60000, 1001),
                   Fraction('23.976'), Fraction('29.97'), Fraction('59.94'), Fraction(30), Fraction(60)))


def _sdr(signature):
    level, matrix, primaries, transfer = signature
    return (level in (0, 1) and matrix in (1, 2, 5, 6) and primaries in (1, 2, 5, 6)
            and transfer in (1, 2, 5, 6))


def _local_reason(shape, size, rate, path, loose):
    import numpy as np
    if shape[:2] != size:
        return 'scale'
    if not shape[5] or len(shape) <= 7 or not shape[7] or not shape[4]:
        return 'unverified source clock'
    pace, grid = shape[4], shape[7]
    if abs(pace - rate) > rate / 10000:
        return 'rate conversion'
    # Only the source clock determines jitter. The separate check below
    # compares decimal output rates with their 1001-based neighbours.
    deviation = np.max(np.abs(grid.ticks * (float(pace) / grid.scale) - np.arange(len(grid.ticks))))
    if deviation > .2:
        return 'irregular source samples'
    if deviation > float(GUARD * pace):
        loose.add(path)
    return None


def _same_samples(cut, media, ahead, rate):
    """A decimal fps is not the same clock as 24000/1001, even if the menu rounds it."""
    # The sample table is in integer ticks. Require the chosen picture to
    # straddle each output instant exactly, without floating-point rounding.
    from math import lcm
    ticks = cut.grid.ticks
    offset = media + ahead - cut.grid.delay
    scale = lcm(rate.numerator, offset.denominator, cut.grid.scale)
    initial = int(offset * scale)
    step = int(scale / rate)
    unit = scale // cut.grid.scale
    for i in range(cut.last - cut.first):
        n = cut.source + i
        point = initial + i * step
        if int(ticks[n]) * unit > point or n+1 < len(ticks) and int(ticks[n+1]) * unit <= point:
            return False
    return True


def _ordinary_intervals(fallback, span):
    lo, hi = span
    runs = []
    for a, b, _ in sorted(fallback):
        if a < hi and lo < b:
            a, b = min(lo, a), max(hi, b)
        if runs and a <= runs[-1][1]:
            runs[-1] = runs[-1][0], max(b, runs[-1][1])
        else:
            runs.append((a, b))
    return runs


def interval_job(job, first, last):
    """Let only the unsupported interval use Studio's exact ordinary graph."""
    spec = job.export_context['transition_cuda']
    for a, b in spec.get('ordinary', ()):
        if first < b and a < last:
            if first < a or last > b:
                raise Unsupported('partition crosses an ordinary interval')
            context = dict(job.export_context)
            del context['transition_cuda']
            context['_transition_matrix'] = spec.get('mark_matrix', False)
            if spec.get('sparse'):
                context['static_cpu'] = dict(sparse=spec['sparse'], native_filter=None)
            return replace(job, export_context=context)
    return job


def plan(job):
    from .export_filtergraph import _DEFAULTS, _transform, direct_video_layout
    from .native_frame_windows import _stream_shape
    from .cuda_effect_route import _fixed_disk
    from .mp4_source_ranges import truncation_check
    from .parallel_video_export import SourceChanged
    from ..system.cache_identity import file_revision
    from ..playback.video_decode_worker import sdr_matrix

    graph = job.direct_video_graph
    info = job.export_context.get('effect_stream') or {}
    s = job.settings
    if (
        not graph
        or not job.duration_seconds
        or getattr(s, 'incremental', False) or not s.fps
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
    if rate not in RATES or w > 4096 or h > 4096 or w*h > 4096*2160 or w % 2 or h % 2:
        raise Unsupported('unsupported output frame clock or surface size')
    if not info and len(layout['base']) < 2:
        raise Unsupported('keep the existing route for unedited media')
    fallback = []
    signature = matrix = None
    versions = {}
    reserve = {}
    clip_ids = set()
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
            or any(v for k, v in (clip.get('effects') or {}).items() if k not in {'blendMode', 'chromaKey'})
            or (clip.get('effects') or {}).get('blendMode', 'normal') != 'normal'
        ):
            raise Unsupported('gaps, transformed or time-dependent inputs retain the standard path')
        path = assets[clip['asset_id']]['canonical_source']
        shape = seen.get(path)
        if shape is None:
            f = Path(path)
            if f.suffix.lower() not in {'.mp4', '.mov'} or not _fixed_disk(f):
                raise Unsupported('input is not a verified local MP4')
            try:
                version = file_revision(path, allow_scan=False)
            except OSError as error:
                raise Unsupported('cannot bind source presentation table') from error
            if missing(path):
                raise Unsupported('source is incomplete')
            disk = f.stat()
            shape = _stream_shape(path, disk.st_size, disk.st_mtime_ns, infer_matrix=False, recording=True,
                                  revision=version)
            if file_revision(path, allow_scan=False) != version:
                raise SourceChanged('读取来源帧表时素材已改变')
            versions[str(f.absolute())] = version
            if (not shape or not _sdr(shape[6]) or (signature and shape[6] != signature)
                    or (matrix and sdr_matrix(shape[6][1], shape[1]) != matrix)):
                raise Unsupported('cannot join inputs with unknown or different colour contracts')
            signature = shape[6]
            matrix = sdr_matrix(signature[1], shape[1])
            reason = _local_reason(shape, (w, h), rate, path, loose)
            if reason:
                reserve[path] = reason
            seen[path] = shape
            identities[str(f.resolve())] = (disk.st_dev, disk.st_ino, disk.st_size, disk.st_mtime_ns)
        edge = b
        if clip['id'] in clip_ids:
            raise Unsupported('ambiguous clip identifier')
        clip_ids.add(clip['id'])
        reason = reserve.get(path)
        if float(clip.get('playback_rate', 1)) != 1:
            reason = 'speed'
        if not reason:
            delta = clip['source_in_ms'] - clip['timeline_in_ms']
            media, ahead = snapped_source(clip, assets[clip['asset_id']], start + a/rate, rate, 1)
            grid = shape[7]
            previous = cuts[-1] if cuts and offset == delta and path in loose else None
            cut = anchor(previous, a, b, path, media, ahead, grid, rate)
            if media < grid.delay or grid.mux != 0 or cut.source < 0 or cut.source + (b-a) > len(grid.ticks):
                reason = 'held frames or delayed origin'
            elif (shape[4] != rate or path in loose) and not _same_samples(cut, media, ahead, rate):
                reason = 'fractional rate drift'
        if reason:
            fallback.append((a, b, reason))
            offset = None
            continue
        offset = delta
        cuts.append(cut)
        clocks[clip['id']] = cut
    if edge != count:
        raise Unsupported('picture timeline ends before the output clock')
    if info:
        lo, hi = info['spans'][0]
        if not 0 <= lo < hi <= count:
            raise Unsupported('effect outside output clock')
        if not any(a < hi and lo < b for a, b, _ in fallback):
            for cut in cuts:
                if cut.first < hi and cut.last > lo:
                    try:
                        cut.stamp(lo)
                        cut.stamp(hi - 1)
                    except Unsupported:
                        fallback.append((lo, hi, 'transition handles'))
                        clocks = {key:c for key,c in clocks.items() if c is not cut}
    if not cuts:
        raise Unsupported('no device-resident intervals')
    # A seam is painted once. If either side needs the ordinary graph,
    # keep the entire seam with that graph, never split it between workers.
    span = info['spans'][0] if info else (count, count)
    ordinary = _ordinary_intervals(fallback, span)
    if sum(b-a for a,b in ordinary) >= count:
        raise Unsupported('no device-resident frames outside the seam')
    if info and signature[1] == 2:
        signature = (1, matrix, *signature[2:])
    return dict(
        cuts=cuts,
        clocks=clocks,
        count=count,
        width=w,
        height=h,
        rate=rate,
        signature=signature,
        mark_matrix=bool(info and next(iter(seen.values()))[6][1] == 2),
        span=span,
        ordinary=ordinary,
        fallback=fallback,
        identities=identities,
        versions=versions,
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
    for lo, hi in spec.get('ordinary', ()):
        edges.update((lo, hi))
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
        if cut.source + hi - cut.first < len(grid.ticks):
            end_trim = f':end_pts={int(cut.stamp(hi) * grid.scale)}'
        else:
            # EOF has no presentation timestamp. Count from the last
            # verified start, without inventing a PTS or dropping the tail.
            end_trim = f',trim=end_frame={hi-lo}'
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
            f'[{inputs}:v:0]settb=1/{grid.scale},trim=start_pts={pts}{end_trim},'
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
    if spec.get('mark_matrix'):
        # The painter resolved an untagged source. Give NVENC the same
        # metadata on the device instead of asking for an impossible scaler.
        graph += f",setparams=range=tv:colorspace={spec['signature'][1]}"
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
            if spec['signature'][1] == 2:
                from ..playback.video_decode_worker import sdr_matrix
                spec.update(signature=(1, sdr_matrix(2, spec['height']), *spec['signature'][2:]),
                            mark_matrix=True)
            if not sparse.get('path') or not 0 < sparse.get('scenes', 0) <= MAX_STATES:
                raise Unsupported('unsupported sparse captions')
            spec.update(sparse=sparse, padded=(padded(spec['width']), padded(spec['height'])))
        budget = temporary_space_estimate(job)
        free = shutil.disk_usage(Path(job.output_path).resolve().parent).free
        from .lane_budget import settled
        requested = requested_segments(job)
        device = settled(device_observation, requested)
        available = psutil.virtual_memory().available
        room = lanes_that_fit(device, available, budget['required_memory_bytes'], requested)
        if free < budget['required_bytes'] or room < 1:
            raise Unsupported('insufficient hardware or workspace headroom')
        pixels = spec['width'] * spec['height']
        if pixels > 1920 * 1080:
            # Scale the byte budgets, never divide the requested concurrency.
            # One requested lane on a roomy 4K card must still be one lane.
            gib = 1024**3
            hd = 1920 * 1080
            vram = (device.get('free_vram_bytes', 0) - gib // 2) * hd
            ram = (available - gib) * 3 * hd
            room = min(room, 2, vram // (pixels * (3*gib//2)),
                       ram // (pixels * max(1, budget['required_memory_bytes']-gib)))
            if room < 1:
                raise Unsupported('insufficient headroom for larger device surfaces')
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
            transition_intervals=dict(standard=spec['ordinary'], reasons=spec['fallback'],
                                      rate=str(spec['rate']), color=spec['signature']),
            parallel_selection=context['parallel_decision'],
            parallel_segments=workers,
            actual_encoder=settings.encoder,
            actual_rate_control=settings.quality_mode,
        )
        if sparse:
            job.completion_metadata['caption_route'] = dict(
                route='card', static=True, segments=workers, backend='overlay_cuda'
            )
        lo, hi = spec['span']
        standard = sum(b-a for a,b in spec['ordinary'])
        painted = 0 if any(a <= lo and hi <= b for a,b in spec['ordinary']) else hi-lo
        note_export(
            'transition_cuda_finished',
            dict(span=spec['span'], standard=spec['ordinary'], reasons=spec['fallback'],
                 device_frames=spec['count'] - standard - painted, raster_frames=painted),
        )
        return result
    except (InterruptedError, SourceChanged):
        raise
    except Exception as error:
        from .export_failure import can_retry_render_route
        evidence = getattr(error, 'evidence', {})
        negotiation = (evidence.get('category') == 'hardware_encoder' and any(
            'impossible to convert between the formats' in line.lower()
            for line in evidence.get('first_errors') or ()))
        if (isinstance(error, OSError) or (not negotiation and not can_retry_render_route(error))
                or (cancelled and cancelled()) or job.completion_metadata.get('published_monotonic')):
            raise
        reason = str(error)[:1200]
        note_export('transition_cuda_fallback', dict(reason=reason))
        job.completion_metadata['transition_fallback'] = reason
        return None
