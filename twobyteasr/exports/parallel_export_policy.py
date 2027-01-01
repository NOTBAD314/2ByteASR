"""Choose export concurrency independently of the frame boundaries of a split command."""
from pathlib import Path
import shutil


def _split_capacity(job, result, requested):
    """Only use extra NVENC sessions for existing, independent HD p2 ranges.

    The direct graph opens one demuxer and decoder per cut. Counting only
    output pixels badly understates its footprint compared to static lanes.
    """
    context = job.export_context
    graph = job.direct_video_graph or {}
    settings = job.settings
    if (not context.get('_split_command') or not graph or requested in (1, 2)
            or settings.encoder != 'h264_nvenc' or settings.preset != 'p2'
            or settings.pixel_format != 'yuv420p' or settings.incremental
            or not 0 < settings.fps <= 60 or job.duration_seconds < 60
            or any(context.get(key) for key in ('_batched_ranges', 'static_cuda', 'static_cpu',
                                                 'effect_stream', 'transition_cuda', 'smart_gop', '_delta_index'))):
        return
    from . import export_memory, lane_budget
    from .command_budget import _used_clips, split_ranges
    from .export_filtergraph import direct_video_layout
    from .parallel_video_export import frame_partitions
    from .static_caption_fallback import physical_cores
    from ..system.memory_budget import memory_status
    device = result.get('device_observation') or {}
    if not device or device.get('unavailable'):
        return
    width = settings.width or graph.get('width', 0)
    height = settings.height or graph.get('height', 0)
    if not width or not height or not 0 < width*height <= export_memory.HD:
        return
    layout = direct_video_layout(graph)
    if not layout or layout['layers']:
        return
    sources = {a['asset_id']: a.get('video_metadata') or {} for a in graph['media_pool']}
    for clip in layout['base']:
        meta = sources.get(clip['asset_id'], {})
        effects = clip.get('effects') or {}
        try:
            pixels = int(meta.get('width') or 0) * int(meta.get('height') or 0)
        except (ValueError, TypeError):
            return
        if (not 0 < pixels <= export_memory.HD or meta.get('generator')
                or effects.get('object_masks') or effects.get('redactions')
                or effects.get('video_keyframes') or effects.get('nestedSequence')):
            return
    if not layout['base']:
        return
    # Never change a lossy encoder's GOP boundaries just to run more
    # commands concurrently. Reuse these exact ranges on a session retry.
    inputs = _used_clips(job)
    ranges = split_ranges(job, frame_partitions(job.duration_seconds, settings.fps, 2), inputs=inputs)
    if len(ranges) <= 2:
        return
    largest = max(sum(a < stop and b > start for a, b, *_ in inputs) for start, stop in ranges)
    mib = export_memory.MIB
    per_process = export_memory.SLOW + largest * export_memory.SLOW_CUT
    # One CUDA context per FFmpeg and decoder surface room for every input.
    # Also reserve at least a GiB on each side for the editor and mixer.
    per_device = (384 + 20 * largest) * mib
    memory = memory_status()
    room = min(result['available_memory_bytes'], memory['available'],
               memory.get('commit_available', memory['available']))
    load = result.get('system_cpu_percent')
    if load is None:
        import psutil
        load = result['system_cpu_percent'] = psutil.cpu_percent(interval=.05)
    limits = dict(cpu=min(physical_cores()//3, 1 if load >= 90 else 2 if load >= 70 else 4),
                  card=(int(device.get('free_vram_bytes', 0))-1024*mib)//per_device,
                  memory=(room-1024*mib)//per_process, load=lane_budget.load_lanes(device),
                  ranges=len(ranges), requested=min(requested or 4, 4))
    lanes = max(1, min(limits.values()))
    if not requested and result.get('history_key'):
        from .export_acceleration import read_history
        from statistics import median
        history = read_history(result['history_key'])
        samples = history.get('samples', {})
        if samples.get(str(lanes)):
            costs = {i: median(samples[str(i)]) for i in range(1, lanes+1) if samples.get(str(i))}
            lanes = min(costs, key=costs.get)
            result['observed_seconds'] = costs
    result.update(segments=lanes, split_ranges=tuple(ranges), split_limits=limits, max_range_inputs=largest,
                  required_memory_bytes=1024*mib + lanes*per_process,
                  required_vram_bytes=1024*mib + lanes*per_device,
                  reason='independent p2 FFmpeg commands within decoder, memory and NVENC budgets')


def temporary_space_estimate(job):
    width = int(job.settings.width or (job.direct_video_graph or {}).get('width') or 1920)
    height = int(job.settings.height or (job.direct_video_graph or {}).get('height') or 1080)
    fps = float(job.settings.fps or 30)
    if job.settings.quality_mode in {'vbr', 'cbr'}:
        bits = max(job.settings.bitrate_kbps, job.settings.max_bitrate_kbps) * 1000
    else:
        # CQ output is content-dependent. This is an estimate, with a second
        # exact-size/free-space check once the video segments are closed.
        quality_scale = max(1., 2 ** ((20-job.settings.quality)/6))
        bits = max(8_000_000, width*height*fps*.4*quality_scale)
    video = int(bits*float(job.duration_seconds or 0)/8)
    audio = int(max(320, job.settings.audio_bitrate_kbps)*1000*float(job.duration_seconds or 0)/8)
    source_audio = 2*audio if float(job.duration_seconds or 0) >= 600 else 0
    return dict(video_bytes=video, audio_bytes=audio, source_audio_bytes=source_audio,
                required_bytes=2*(video+audio)+source_audio+1024**3,
                required_memory_bytes=max(3*1024**3, width*height*8*32))


def parallel_decision(job, ffmpeg_path=None):
    from .parallel_video_export import requested_segments
    requested = requested_segments(job)
    automatic=requested==0
    result = dict(mode='auto' if automatic else 'single' if requested==1 else 'dual' if requested==2 else 'parallel',
        requested_segments=requested, segments=1, preview='live', reason='explicit single-session export' if requested==1 else 'standard single-session export')
    effect = job.export_context.get('effect_stream') or {}
    sliceable = isinstance(effect,dict) and effect.get('sliceable') and job.direct_video_graph
    if effect and not sliceable:
        result['reason'] = 'effect windows stream once into the final encode'
        return result
    if requested == 1 and not ffmpeg_path: return result
    if not job.settings.encoder.endswith('_nvenc') and not (sliceable and job.settings.encoder=='libx264'):
        result['reason'] = 'two sessions require an available NVENC encoder'; return result
    if (job.settings.container not in {'mp4', 'mov', 'mkv'} or job.settings.fps <= 0
            or (job.duration_seconds or 0) <= 0 or job.composition_resolved or job.edit_segments):
        result['reason'] = 'output clock, container or composed video is outside the verified native route'; return result
    if job.direct_video_graph and not sliceable:
        from .export_filtergraph import simple_video_clips
        if simple_video_clips(job.direct_video_graph) is None:
            result['reason'] = 'video graph requires the full compositor'; return result
    estimate = temporary_space_estimate(job)
    result.update(estimate)
    parent = Path(job.output_path).resolve().parent
    while not parent.exists(): parent = parent.parent
    result['free_disk_bytes'] = shutil.disk_usage(parent).free
    try:
        import psutil
        result['available_memory_bytes'] = psutil.virtual_memory().available
    except (ImportError, OSError):
        result['reason'] = 'available memory could not be verified'; return result
    native = job.export_context.get('native_windows')
    # The native routes count main memory for each session below.
    if not native and result['available_memory_bytes'] < estimate['required_memory_bytes']:
        result['reason'] = 'available memory is below the two-session budget'; return result
    if result['free_disk_bytes'] < estimate['required_bytes']:
        result['reason'] = 'temporary disk cannot hold two video segments and the staged output'; return result
    if ffmpeg_path:
        from .export_acceleration import device_observation,history_key,read_history
        from .lane_budget import settled
        device=settled(device_observation,requested);result['device_observation']=device
        if not device.get('unavailable'):
            try:result['history_key']=history_key(job,device,ffmpeg_path)
            except (OSError,ValueError):pass
    if requested==1:return result
    if sliceable:
        import os
        per_worker=max(512*1024**2, int(effect['width'])*int(effect['height'])*160)
        capacity=min(4,max(1,(os.cpu_count() or 2)//4),result['available_memory_bytes']//per_worker)
        # A separate lossy encoder changes GOP decisions at the seam. Preserve the
        # default export's decoded pixels; use segmented encoding on explicit selection.
        desired=requested or 1
        result.update(segments=max(1,min(capacity,desired)),reason='independent CPU effect frame ranges' if requested else 'preserve the single-stream encode')
        return result
    if native:
        from .lane_budget import MOST, load_lanes
        device = result.get('device_observation') or {}
        pixels = native['width'] * native['height']
        frames = float(job.duration_seconds) * float(job.settings.fps)
        per_session = max(384*1024**2, pixels*180)
        cuts = native.get('cut_parallel')
        if cuts:
            per_session = max(per_session, 1024**3)
        capacity = min(6 if cuts else 4, int(device.get('free_vram_bytes',0))//per_session,
                       (int(result['available_memory_bytes'])-1024**3)//max(512*1024**2,pixels*100))
        beside = load_lanes(device, requested)
        if beside < MOST:
            capacity = min(capacity, beside)
        if capacity < 2:
            result['reason'] = 'insufficient device headroom for additional sessions'
            return result
        from .export_acceleration import read_history
        history = read_history(result['history_key']) if result.get('history_key') else {}
        if automatic and history.get('session_failure_until',0) > __import__('time').time():
            result['reason'] = 'recent concurrent session failure'
            return result
        if cuts:
            capacity = min(capacity, len(native['windows']))
            # Four sessions already saturate the high quality encoder. Keep
            # five and six available as explicit upper bounds.
            suggested = min(4, len(native['windows']))
        elif native.get('windows'):
            suggested = min(4, len(native['windows']))
        elif native.get('shader_gpu'):
            runs = native.get('runs', ())
            suggested = min(4,len(runs)) if len(runs)>1 else (2 if frames>=3600 else 1)
        elif native.get('geometry'):
            suggested = 2 if frames>=1200 else 1
        elif native.get('caption_layers'):
            # Measured 2026-12-09 (1080p60): each session pays 1-2 s to open the card.
            # 30 s: one 6.6-7.5 s, two 9.0-9.8 s; 60 s: one 11.9-12.5 s, two 8.4-9.2 s,
            # three 8.6-9.8 s.
            suggested = 1 if frames<2400 else 2
        elif frames>=900 and not native.get('mask') and not job.ass_path:
            suggested = 3 if frames<2400 else 4
        elif native.get('caption_guard') and frames>=2400:
            suggested = 3
        elif frames >= 2400:
            suggested = 4
        elif native.get('mask') and frames >= 450:
            suggested = 3
        else:
            suggested = 2 if frames >= 900 else 1
        sessions = min(capacity, requested or suggested)
        if automatic and suggested>1 and not native.get('geometry'):
            from statistics import median
            samples = history.get('samples',{})
            costs = {i:median(samples[str(i)]) for i in range(1,capacity+1) if samples.get(str(i))}
            if 1 in costs and sessions in costs:
                sessions = min(costs, key=costs.get)
                result['observed_seconds'] = costs
        result.update(segments=sessions, preview='first segment live' if sessions>1 else 'live',
                      reason='native effect windows; selected by frame workload and available NVENC resources')
        return result
    if automatic:
        device=result.get('device_observation') or {}
        if device.get('unavailable') or not device:
            result['reason']='automatic: current device memory/load is unavailable';return result
        width=int(job.settings.width or (job.direct_video_graph or {}).get('width') or 1920)
        height=int(job.settings.height or (job.direct_video_graph or {}).get('height') or 1080)
        result['required_vram_bytes']=max(512*1024**2,width*height*256)
        if device['free_vram_bytes']<result['required_vram_bytes']:
            result['reason']='automatic: free device memory is below the two-session budget';return result
        import psutil
        result['system_cpu_percent']=psutil.cpu_percent(interval=.05)
        if (result['system_cpu_percent']>=90 or device['encoder_percent']>=75
                or device['decoder_percent']>=85 or device['gpu_percent']>=90):
            result['reason']='automatic: current CPU/GPU load leaves insufficient headroom';return result
        if job.duration_seconds<60:
            result['reason']='automatic: short export cannot reliably amortize parallel startup and final mux';return result
        # A deliberately conservative initial estimate. Full successful elapsed
        # times (including preparation, mux and checks) replace it for repeated
        # workloads. No synthetic calibration is performed on the click path.
        pixels=width*height*float(job.settings.fps)*float(job.duration_seconds)
        single=pixels/1_000_000_000
        dual=single/1.30+2
        estimate_source='conservative pixel-work estimate including 2s startup/mux allowance'
        from .export_acceleration import read_history
        history=read_history(result['history_key']) if result.get('history_key') else {}
        if history.get('session_failure_until',0)>__import__('time').time():
            result['reason']='automatic: recent concurrent-session failure; cooldown uses single session';return result
        samples=history.get('samples',{})
        if samples.get('1') and samples.get('2'):
            import statistics
            single=statistics.median(samples['1']);dual=statistics.median(samples['2'])
            estimate_source='recent complete exports of the same device, driver, media and output settings'
        result.update(estimated_single_seconds=single,estimated_dual_seconds=dual,cost_source=estimate_source)
        if single-dual<max(1.,single*.03):
            result['reason']='automatic: expected complete-task saving does not cover startup/mux/check overhead';return result
    result.update(segments=2, preview='first segment live',
        reason='automatic two-session NVENC; supported native route, positive complete-task saving and available resources' if automatic else 'explicit two-session NVENC; supported native video graph and sufficient memory/temporary disk',
        duration_note='short export; extra probes and mux may offset gains' if job.duration_seconds < 120 else 'long export')
    _split_capacity(job, result, requested)
    return result
