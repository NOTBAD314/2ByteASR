"""Static CPU overlays on exact frame partitions, with one continuous audio mix."""
from dataclasses import replace
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import os
import shutil

from .cut_frames import clip_frames, frame_count, snapped_source


@lru_cache(maxsize=1)
def physical_cores():
    try:
        import psutil
        cores = psutil.cpu_count(logical=False)
    except (ImportError, OSError):
        cores = None
    return cores or max(1, (os.cpu_count() or 2) // 2)


def thread_budget(workers=1, inputs=1):
    """Filter workers are per graph, decode workers are per input."""
    share = max(1, physical_cores() // max(1, workers))
    filters = min(8, max(1, share // 2))
    return filters, min(8, max(1, (share - filters) // max(1, inputs)))


def cfr_source(path, stamp, fps):
    """Only align a millisecond trim when the sample tables prove this clock."""
    from .native_frame_windows import _stream_shape
    nearest = round(stamp * fps) / fps
    if stamp < 0 or abs(nearest - stamp) > Fraction(1, 1000):
        return None
    try:
        source = Path(path)
        if source.suffix.lower() not in ('.mp4', '.mov'):
            return None
        stat = source.stat()
        shape = _stream_shape(str(source), stat.st_size, stat.st_mtime_ns, infer_matrix=False)
    except (ImportError, OSError, ValueError, IndexError, RuntimeError):
        return None
    if shape and shape[5] and shape[4] == fps and nearest < shape[2]:
        return nearest, shape[2]
    return None


def exact_ranges(job, most=None):
    """Whether separate frame ranges give the frames of one long encode: plain cuts of films with a constant frame rate."""
    from .export_filtergraph import direct_video_layout
    settings, graph = job.settings, job.direct_video_graph
    if (not graph or job.preview_url
            or not settings.encoder.endswith('_nvenc') or settings.container not in ('mp4', 'mov')
            or job.composition_resolved or job.edit_segments or job.video_graph
            or any(job.export_context.get(k) for k in ('effect_stream', 'effects_prepared',
                                                       'native_windows', 'raw_video_input'))):
        return False
    layout = direct_video_layout(graph)
    if not layout or layout['layers'] or not layout['base'] or (most and len(layout['base']) > most):
        return False
    rate = Fraction(str(settings.fps)).limit_denominator(100100)
    start = Fraction(str(job.start_seconds or 0))
    end = start + Fraction(str(job.duration_seconds))
    count = frame_count(job.duration_seconds, rate)
    assets = {a['asset_id']: a for a in graph['media_pool']}
    for clip in layout['base']:
        left = max(start, Fraction(clip['timeline_in_ms'], 1000))
        right = min(end, Fraction(clip['timeline_out_ms'], 1000))
        if right <= left:
            continue
        # Quantize on the global grid, never from the rounded clip duration.
        first, last = clip_frames(clip, start, rate, count)
        if first >= last:
            continue
        if (clip.get('playback_rate', 1) != 1
                or (clip.get('effects') or {}).get('object_masks')):
            return False
        asset = assets[clip['asset_id']]
        shown, _ = snapped_source(clip, asset, start + first/rate, rate, 1)
        clock = cfr_source(asset['canonical_source'], shown, rate)
        if not clock or clock[0] + (last-first-1)/rate >= clock[1]:
            return False
    return True


def parallel_workers(job):
    from .parallel_video_export import requested_segments
    from .parallel_export_policy import temporary_space_estimate
    from .export_acceleration import device_observation
    from .static_caption_cuda import capacity, Unsupported
    import psutil
    settings = job.settings
    requested = requested_segments(job)
    if requested == 1 or job.duration_seconds <= 60 or not exact_ranges(job, 32):
        return 1
    rate = Fraction(str(settings.fps)).limit_denominator(100100)
    budget = temporary_space_estimate(job)
    available = psutil.virtual_memory().available
    if (available < budget['required_memory_bytes'] or
            shutil.disk_usage(Path(job.output_path).parent).free < budget['required_bytes']):
        return 1
    try:
        return capacity(round(job.duration_seconds * rate), settings.width*settings.height,
                        0, min(requested or 4, max(1, physical_cores() // 4)),
                        device_observation(), available)
    except Unsupported:
        return 1


def batched_ranges(job):
    """Frame ranges with few cuts each, when all cuts at once would not fit the free main memory. Otherwise None."""
    from . import export_memory
    if not export_memory.enabled() or not job.direct_video_graph:
        return None
    from .command_budget import _used_clips
    from .parallel_export_policy import temporary_space_estimate
    import psutil
    rows = _used_clips(job)
    settings = job.settings
    if not rows or export_memory.open_at_once(settings.width*settings.height, len(rows), psutil.virtual_memory().available) >= len(rows):
        return None
    if (not exact_ranges(job)
            or shutil.disk_usage(Path(job.output_path).parent).free < temporary_space_estimate(job)['required_bytes']):
        return None
    count = frame_count(job.duration_seconds, Fraction(str(settings.fps)).limit_denominator(100100))
    return export_memory.batches([row[0] for row in rows], count)


def attempt(job, binary, sparse, native_filter, progress, cancelled, trace):
    from .export_run_log import note_export
    from .parallel_video_export import SourceChanged, render_parallel_native, requested_segments
    try:
        batched = batched_ranges(job)
        workers = 1 if batched else parallel_workers(job)
        if workers < 2 and not batched:
            return None
        decision = dict(segments=workers, requested_segments=requested_segments(job),
                        reason=f'{len(batched)} batches of cuts, one after another; main memory is short' if batched
                        else 'static CPU overlays on exact CFR ranges')
        context = dict(job.export_context, parallel_decision=decision,
                       static_cpu=dict(sparse=sparse, native_filter=native_filter))
        if batched:
            context['_batched_ranges'] = batched
        settings = job.settings
        if settings.audio_codec == 'copy':
            settings = replace(settings, audio_codec='aac')
        ready = replace(job, ass_path='', settings=settings, export_context=context)
        note_export('parallel_selection', decision)
        result = render_parallel_native(binary, ready, progress=progress, cancelled=cancelled, trace=trace)
        job.completion_metadata.update(parallel_selection=decision, parallel_segments=decision['segments'])
        return result
    except (InterruptedError, SourceChanged):
        raise
    except Exception as exc:
        if job.completion_metadata.get('published_monotonic'):
            raise
        if cancelled and cancelled():
            raise InterruptedError('render cancelled') from exc
        note_export('static_cpu_retry', dict(error=str(exc)[:800]))
        job.completion_metadata.update(parallel_segments=1,
            parallel_selection=dict(segments=1, reason='static CPU serial retry'))
        return None
