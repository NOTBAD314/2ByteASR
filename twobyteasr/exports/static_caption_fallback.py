"""Static CPU overlays on exact frame partitions, with one continuous audio mix."""
from dataclasses import replace
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
import math
import os
import shutil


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


def parallel_workers(job):
    from .parallel_video_export import requested_segments
    from .export_filtergraph import direct_video_layout
    from .parallel_export_policy import temporary_space_estimate
    from .export_acceleration import device_observation
    from .static_caption_cuda import capacity, Unsupported
    from ..timeline.clip_time_mapper import project_to_source_exact
    import psutil
    settings, graph = job.settings, job.direct_video_graph
    requested = requested_segments(job)
    if (requested == 1 or not graph or job.duration_seconds <= 60 or job.preview_url
            or not settings.encoder.endswith('_nvenc') or settings.container not in ('mp4', 'mov')
            or job.composition_resolved or job.edit_segments or job.video_graph
            or any(job.export_context.get(k) for k in ('effect_stream', 'effects_prepared',
                                                       'native_windows', 'raw_video_input'))):
        return 1
    layout = direct_video_layout(graph)
    if not layout or layout['layers'] or not layout['base'] or len(layout['base']) > 32:
        return 1
    rate = Fraction(str(settings.fps)).limit_denominator(100100)
    start = Fraction(str(job.start_seconds or 0))
    end = start + Fraction(str(job.duration_seconds))
    assets = {a['asset_id']: a['canonical_source'] for a in graph['media_pool']}
    for clip in layout['base']:
        left = max(start, Fraction(clip['timeline_in_ms'], 1000))
        right = min(end, Fraction(clip['timeline_out_ms'], 1000))
        if right <= left:
            continue
        # Quantize on the global grid, never from the rounded clip duration.
        left = start + math.ceil((left-start)*rate)/rate
        if left >= right:
            continue
        if (clip.get('playback_rate', 1) != 1
                or (clip.get('effects') or {}).get('object_masks')):
            return 1
        origin = project_to_source_exact(clip, left)
        clock = cfr_source(assets[clip['asset_id']], origin, rate)
        if not clock or clock[0] + right-left > clock[1] + Fraction(1, 1000):
            return 1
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


def attempt(job, binary, sparse, native_filter, progress, cancelled, trace):
    from .export_run_log import note_export
    from .parallel_video_export import SourceChanged, render_parallel_native, requested_segments
    try:
        workers = parallel_workers(job)
        if workers < 2:
            return None
        decision = dict(segments=workers, requested_segments=requested_segments(job),
                        reason='static CPU overlays on exact CFR ranges')
        context = dict(job.export_context, parallel_decision=decision,
                       static_cpu=dict(sparse=sparse, native_filter=native_filter))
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
