"""Aligned CFR edits: closed source windows, guarded NVENC lanes and one subtitle clock."""
from fractions import Fraction
from pathlib import Path
import time


def eligible(job, spec):
    settings = job.settings
    rate = Fraction(str(spec['fps'])).limit_denominator(100100)
    origin = Fraction(str(job.start_seconds or 0))
    size = Fraction(str(job.duration_seconds or 0)) * rate
    if (settings.encoder != 'h264_nvenc' or settings.container != 'mp4'
            or settings.pixel_format != 'yuv420p' or settings.preset not in ('p2', 'p4')
            or settings.quality_mode != 'cq' or settings.quality != 22
            or rate not in (30, 60) or (spec['width'], spec['height']) != (1920, 1080)
            or size.denominator != 1 or (origin * rate).denominator != 1
            or not 1 <= len(spec['windows']) <= 48 or job.export_context.get('effect_stream')
            or spec.get('gpu_color') or spec['color'][0] not in (0, 1)):
        return False
    cursor = 0
    for (a, b), (kind, graph, local) in spec['windows'].items():
        if (a != cursor or b <= a or kind != 'native' or not local or not local['regular']
                or local.get('shader_gpu') or local.get('mask') or local.get('geometry') or local.get('static_grade')
                or local.get('video_delay') or local.get('color_signature') != spec['color']
                or ((origin + local['offset']) * rate).denominator != 1):
            return False
        cursor = b
    return cursor == size


def _interior_idr(local, frame, offset, fps, cancelled):
    """Bounded seek to a closed H.264 GOP. A failed hint leaves the original cut intact."""
    from .precise_gop import _local_bounds
    from .smart_gop import _video
    path = Path(local['path'])
    if path.suffix.lower() not in ('.mp4', '.mov') or local.get('decode_path', local['path']) != local['path']:
        return ()
    try:
        import av
        with av.open(str(path), timeout=4) as source:
            video, length, step = _video(source, fps)
            if length != 4:
                return ()
            lo = frame + offset
            if not 0 < lo < video.frames:
                return ()
            bounds = _local_bounds(path, source, video, step, lo, video.frames, cancelled)
            return tuple(i - offset for i in bounds if 0 < i < video.frames)
    except InterruptedError:
        raise
    except (OSError, ValueError, ImportError):
        return ()


def align_windows(job, spec, lanes, cancelled):
    """Prefer an edit; add at most lanes-1 verified seek points inside an oversized clip."""
    from .export_validation import _check_cancelled
    windows = spec['windows']
    total = max(b for a, b in windows)
    fps = Fraction(str(spec['fps'])).limit_denominator(100100)
    origin = Fraction(str(job.start_seconds or 0))
    if lanes < 2 or total < 2*lanes*fps:
        return
    target = Fraction(total, lanes)
    result = {}
    inserted = []
    for (a, b), entry in windows.items():
        splits = set()
        local = entry[2]
        if b - a > target * Fraction(5, 4):
            offset = int((origin + local['offset']) * fps)
            for i in range(1, lanes):
                goal = round(i * target)
                if min(goal - a, b - goal) < target / 4:
                    continue
                _check_cancelled(cancelled)
                candidates = [x for x in _interior_idr(local, goal, offset, fps, cancelled)
                              if a < x < b and abs(x-goal) < target / 4]
                if candidates:
                    splits.add(min(candidates, key=lambda x: abs(x-goal)))
        left = a
        for right in sorted(splits):
            result[left, right] = entry
            inserted.append(right)
            left = right
        result[left, b] = entry
    if inserted and 4 <= len(result) <= 48:
        spec['windows'] = result
        spec['cut_idr_boundaries'] = tuple(inserted)
        job.completion_metadata['cut_idr_boundaries'] = inserted


def single_windows(job, graph, local, cancelled):
    """Split a single eligible long clip only if all lane starts have closed IDRs."""
    from .parallel_video_export import requested_segments
    requested = requested_segments(job)
    if (not job.ass_path or not job.duration_seconds or job.export_context.get('_roughcut_part')
            or requested in (1, 2, 3) or (not requested and job.duration_seconds < 60)
            or local.get('sample_floor') or local.get('underlay') or local.get('static_grade')
            or local.get('decode_path') != local.get('path') or not local.get('regular')
            or not local.get('device_key') or not local.get('color_signature')):
        return None
    count = int(Fraction(str(job.duration_seconds)) * Fraction(str(local['fps'])))
    plan = dict(windows={(0, count): ('native', graph, local)}, graph=graph,
                identities={local['path']:local['identity']}, color=local['color_signature'],
                gpu_color=False, width=local['width'], height=local['height'],
                geometry=False, device_key=local['device_key'], fps=local['fps'])
    if not eligible(job, plan):
        return None
    lanes = requested or 4
    align_windows(job, plan, lanes, cancelled)
    if len(plan['windows']) != lanes:
        job.completion_metadata.pop('cut_idr_boundaries', None)
        return None
    return plan


def prepare_layers(job, spec, folder, cancelled):
    from .parallel_video_export import requested_segments
    requested = requested_segments(job)
    if requested in (1, 2, 3) or (not requested and (job.duration_seconds or 0) < 60):
        return
    if not eligible(job, spec):
        return
    if not spec.get('cut_idr_boundaries'):
        align_windows(job, spec, requested or 4, cancelled)
    if len(spec['windows']) < 4:
        return
    spec['cut_parallel'] = True
    if job.ass_path:
        spec['cut_folder'] = folder


def _use_blend(job, spec, data, hit):
    spec['cut_blends'] = data
    job.completion_metadata['cut_overlay'] = dict(
        frames=len(data['mapping']), distinct=len(data['pictures']), box=data['box'],
        mode='nv12', cached=hit, changes=1+sum(x != y for x, y in zip(data['mapping'], data['mapping'][1:])))
    job.completion_metadata['caption_route'] = dict(route='card')


def prepare_overlay(job, spec, folder, cancelled, key):
    """Prefer a bounded on-device blend. If unavailable, keep the existing ASS paths."""
    from .gpu_caption_layers import enabled, planned
    from .studio_render import native_ass_filter
    from .export_run_log import note_export
    from .export_validation import _check_cancelled
    from .export_performance import export_phase
    import os

    data = None
    _check_cancelled(cancelled)
    if (os.name == 'nt' and enabled(job) and spec['color'][0] == 1
            and all(local.get('decode_path', local['path']) == local['path']
                    for _, _, local in spec['windows'].values())):
        try:
            from av.video.frame import CudaContext
            from .cut_caption import raster
            with export_phase('cut_caption_raster'):
                data = raster(Path(spec['device_key'][0]), job, spec, folder, cancelled)
        except InterruptedError:
            raise
        except (ImportError, ValueError, RuntimeError, OSError) as error:
            _check_cancelled(cancelled)
            note_export('cut_caption_unavailable', dict(reason=str(error)[:300]))
    if data:
        from .cut_caption import retain
        retain(key, data)
        _use_blend(job, spec, data, False)
        return
    cfg = dict(spec, regular=True, color_signature=spec['color'])
    layers = planned(job, cfg, native_ass_filter(job), folder, cancelled)
    if layers:
        spec['caption_layers'] = dict(layers, start=str(Fraction(str(job.start_seconds or 0))))
        job.completion_metadata['cut_overlay'] = dict(
            frames=layers['frames'], distinct=layers['distinct'], changes=len(layers['changes']),
            box=layers['box'], mode='ffmpeg_cuda')
    else:
        job.completion_metadata['cut_overlay'] = dict(mode='software_ass')


def admit(ffmpeg, job, maximum, cancelled):
    """Overlap the dynamic session probe with CPU-only caption preparation."""
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    spec = job.export_context['native_windows']
    folder = spec.pop('cut_folder', None)
    if folder is None:
        return negotiate(ffmpeg, job, maximum, cancelled)
    from .gpu_caption_layers import enabled
    from .export_validation import _check_cancelled
    _check_cancelled(cancelled)
    key = data = None
    if enabled(job):
        from .cut_caption import cached, cache_key
        key = cache_key(job, spec)
        data = cached(key)
    if data:
        # Check headroom on each job, then measure the actual new sessions
        # on first submission. No encoder allocation is retained or assumed.
        _use_blend(job, spec, data, True)
        spec['live_admission'] = True
        return maximum
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='export-capacity') as pool:
        pending = pool.submit(copy_context().run, negotiate, ffmpeg, job, maximum, cancelled)
        prepare_overlay(job, spec, folder, cancelled, key)
        return pending.result()


def partitions(windows, lanes, *, resident=False):
    """Choose actual cut boundaries nearest equal work. Each batch is decoder-bounded."""
    from .roughcut_windows import MAX_BATCH_INPUTS, encoding_batches
    entries = [(a, b, payload[2]) for (a, b), payload in windows.items()]
    # NV12 lanes open one source window at a time. The command-line
    # input bound must not silently create extra NVENC sessions on backoff.
    limit = len(entries) if resident else MAX_BATCH_INPUTS
    if len(entries) < lanes or len(entries) > lanes * limit:
        return encoding_batches(windows, lanes)
    first = 0
    result = {}
    for i in range(1, lanes + 1):
        remaining = lanes - i
        low = max(first + 1, len(entries) - remaining * limit)
        high = min(len(entries) - remaining, first + limit)
        edge = min(range(low, high + 1),
                   key=lambda j: abs(entries[j-1][1]*lanes - entries[-1][1]*i))
        batch = tuple(entries[first:edge])
        result[batch[0][0], batch[-1][1]] = ('batch', batch, None)
        first = edge
    return result


def _probe(ffmpeg, job, count, folder, cancelled):
    """Open simultaneous real outputs. Every video stream must emit packets."""
    from ..rendering.advanced_renderer import _run_streaming_process
    from .studio_render import _quality_arguments, encoder_device_arguments
    from .parallel_video_export import session_exhausted
    settings = job.settings
    command = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin', '-xerror',
               '-f', 'lavfi', '-i', 'color=black:size=1920x1080:rate=30:duration=0.1']
    for _ in range(count):
        command.extend(['-map', '0:v:0'])
    command.extend(['-c:v', settings.encoder, *encoder_device_arguments(settings.encoder),
                    *_quality_arguments(settings.encoder, settings), '-preset', settings.preset,
                    '-pix_fmt', 'yuv420p'])
    files = [Path(folder)/f'nv-{count}-{i}.txt' for i in range(count)]
    for i, path in enumerate(files):
        command.extend([f'-stats_enc_post:v:{i}', str(path)])
    command.extend(['-f', 'null', '-'])
    deadline = time.monotonic() + 12
    try:
        code, log = _run_streaming_process(command, purpose='NVENC parallel capacity check',
                                          cancelled=lambda: (cancelled and cancelled()) or time.monotonic() > deadline)
    except InterruptedError:
        if cancelled and cancelled():
            raise
        return 'timeout'
    if code:
        return 'capacity' if session_exhausted(RuntimeError(str(log))) else 'unavailable'
    return 'ok' if all(path.is_file() and path.stat().st_size for path in files) else 'unverified'


def negotiate(ffmpeg, job, maximum, cancelled):
    """Find the largest validated concurrency within the user's and device's budget."""
    from .export_scratch import scratch_folder
    from .export_validation import _check_cancelled
    from .export_performance import export_phase
    record = job.completion_metadata.setdefault('nvenc_admission', [])
    with scratch_folder('.parallel-video-', Path(job.output_path).resolve().parent) as folder:
        with export_phase('nvenc_admission'):
            for count in range(maximum, 1, -1):
                _check_cancelled(cancelled)
                before = time.perf_counter()
                status = _probe(ffmpeg, job, count, folder, cancelled)
                record.append(dict(count=count, status=status, seconds=time.perf_counter()-before))
                _check_cancelled(cancelled)
                if status == 'ok':
                    return count
                if status == 'unverified':  # this FFmpeg gives no evidence, with fewer sessions neither
                    break
                if status == 'timeout':     # slow, not refused. A session that does not open later costs one lane at a time
                    return 2
    return 1
