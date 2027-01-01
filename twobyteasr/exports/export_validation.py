"""Validate staged production bytes before publishing an output filename."""
import json
import math
import os
import subprocess
import time
import uuid
from functools import wraps
from inspect import signature
from pathlib import Path
from ..system.processes import popen_hidden_subprocess, run_hidden_subprocess


def positive_number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) and number > 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


def completion_statistics(path, metadata):
    """Cross-check the final container rate, never the encoder target/video rate."""
    container = metadata.get('format', {})
    size = Path(path).stat().st_size
    duration = positive_number(container.get('duration'))
    measured = size * 8 / duration if duration else None
    reported = positive_number(container.get('bit_rate'))
    difference = abs(reported - measured) / measured if reported and measured else None
    verified = difference is not None and difference <= .01
    return {
        'size_bytes': size, 'duration_seconds': duration,
        'average_bitrate_bps': reported if verified else measured,
        'metadata_bitrate_bps': reported, 'calculated_bitrate_bps': measured,
        'bitrate_relative_error': difference,
        'bitrate_source': (metadata.get('metadata_backend','ffprobe')+'.format.bit_rate' if verified else
                           'file_bytes*8/container_duration' if measured else 'unavailable'),
    }


def observer_of(kwargs):
    return kwargs.get('progress') or (lambda payload: None)


def _once_more_if_the_table_was_wrong(function, job, tell, args, kwargs):
    """Start over with a fully decoded index when a source's packet table did not hold (``export_media``).

    Once for every file it happens to: a film can use more than one damaged recording."""
    from copy import deepcopy
    from .export_media import distrusted_table
    from .export_run_log import note_export
    context = deepcopy(getattr(job, 'export_context', {}))
    again = set()
    while True:
        try:
            return function(*args, **kwargs)
        except Exception as exc:
            cancelled, wrong = kwargs.get('cancelled'), distrusted_table(exc)
            if (not wrong or wrong in again or (cancelled and cancelled())
                    or published_output_path(job) is not None):
                raise
            again.add(wrong)
            note_export('packet_table_distrusted', dict(path=wrong, reason=str(exc)[:2000]))
        tell({'notice': '源视频里有坏掉的画面，正在完整检查一遍，然后重新开始编码。'})
        job.export_context.clear()
        job.export_context.update(deepcopy(context))


def record_completion(function):
    """Own one transient receipt across prepared jobs, route delegation and retry."""
    parameters = signature(function)
    @wraps(function)
    def run(*args, **kwargs):
        arguments=parameters.bind(*args,**kwargs).arguments
        job = arguments['job']
        receipt = job.completion_metadata
        nested = receipt.get('_receipt_active', False)
        if not nested:
            requested_start = receipt.get('requested_started_monotonic')
            receipt.clear()
            receipt.update(started_monotonic=requested_start if requested_start is not None else time.monotonic(),
                           _receipt_active=True)
            observer = kwargs.get('progress')
            def track_progress(payload):
                if payload.get('stage') == 'encode' and 'first_progress_seconds' not in receipt:
                    # Ignore probes, image pre-render, audio mix and zero-frame
                    # heartbeats. A progress sample is an upper bound on latency.
                    frame = str(payload.get('frame', '')).strip()
                    stamp = str(payload.get('out_time_ms', '')).strip()
                    if (frame.isdecimal() and int(frame) > 0) or (stamp.isdecimal() and int(stamp) > 0):
                        receipt['first_progress_seconds'] = time.monotonic() - receipt['started_monotonic']
                        if 'first_frame_seconds' not in receipt:
                            receipt['first_frame_seconds'] = receipt['first_progress_seconds']
                            receipt['first_frame_basis'] = 'first_positive_video_progress'
                if payload.get('stage'):
                    job.export_context['active_stage'] = payload['stage']
                job.export_context['last_progress'] = dict(payload)
                if any(key in payload for key in ('out_time_us','out_time_ms','out_time','frame')):
                    job.export_context['media_progress'] = dict(payload)
                if observer:
                    observer(payload)
            if 'progress' in parameters.parameters:
                kwargs['progress'] = track_progress
        log = token = None
        error = None
        from .export_run_log import begin_export_log, end_export_log, note_export
        def event(name,**fields):
            if nested:return
            try:
                from ..diagnostics.event_log import emit
                project=arguments.get('project')
                emit(name,task_id=(getattr(job,'export_context',None) or {}).get('job_id'),
                     project_id=getattr(project,'project_id',None),backend=function.__name__,**fields)
            except Exception:pass
        try:
            graph = getattr(job, "direct_video_graph", None) or getattr(job, "video_graph", None)
            if graph and graph.get('audio_mix') is not None:
                job.export_context['expected_output_audio'] = bool(graph['audio_mix'])
            log_started = time.perf_counter()
            if not nested and 'ffmpeg_path' in parameters.parameters:
                ffmpeg = parameters.bind(*args, **kwargs).arguments['ffmpeg_path']
                log, token = begin_export_log(ffmpeg, job)
            elif not nested and 'ffmpeg' in parameters.parameters:
                ffmpeg = parameters.bind(*args, **kwargs).arguments['ffmpeg']
                log, token = begin_export_log(ffmpeg, job)
            if log is not None:
                receipt['diagnostics_path'] = str(log.path)
                receipt['log_start_seconds'] = time.perf_counter()-log_started
            if not nested and ('ffmpeg' in arguments or 'ffmpeg_path' in arguments):
                from .hdr_notice import hdr_sources, warning_text
                sources = hdr_sources(arguments.get('ffmpeg') or arguments.get('ffmpeg_path'), job, arguments.get('cancelled'))
                if sources:
                    receipt['hdr_sources'] = sources
                    note_export('hdr_to_eight_bit', {'sources': sources})
                    if observer:
                        observer({'notice': warning_text()})
            note_export('render_backend', {'function': function.__name__, 'module': function.__module__})
            from contextlib import nullcontext
            from ..diagnostics.event_log import operation
            event('video.export.started',result='started')
            context=nullcontext() if nested else operation('video.export',task_id=(getattr(job,'export_context',None) or {}).get('job_id'),
                    project_id=getattr(arguments.get('project'),'project_id',None))
            with context:
                if nested:
                    result = function(*args, **kwargs)
                else:
                    result = _once_more_if_the_table_was_wrong(function, job, observer_of(kwargs), args, kwargs)
            event('video.export.completed',result='completed',stage='published')
            return result
        except BaseException as exc:
            from .finished_film import kept_failure
            exc = error = kept_failure(receipt, exc)
            # Once validated bytes have been committed, a late observer or
            # temporary-directory cleanup failure cannot undo that fact.
            published = published_output_path(job)
            from ..diagnostics.event_log import exception_info
            if published is not None:
                outcome, level, result = 'warning', 'WARN', 'completed'
            elif isinstance(exc, InterruptedError) and arguments.get('cancelled') and arguments['cancelled']():
                outcome, level, result = 'cancelled', 'INFO', 'cancelled'
            else:
                outcome, level, result = 'failed', 'ERROR', 'failed'
            event('video.export.' + outcome, level=level, result=result,
                  stage='after_publication' if published is not None else function.__name__,
                  exception=exception_info(exc))
            from .export_resources import let_go
            let_go(exc)         # before the caller tries another route: this one's encoders and decoders close now
            if published is not None:
                if isinstance(exc, Exception):
                    _completion_warning(job, 'after_publication', exc)
                    return published
            elif not nested:
                receipt.clear()
            raise exc
        finally:
            if not nested:
                from .finished_film import drop
                drop()
                from .render_lifecycle import RenderRun
                owner = arguments.get('cancelled')
                if isinstance(owner, RenderRun):
                    owner.reclaim()
            try:
                if log is not None:
                    try:
                        closing = time.perf_counter()
                        end_export_log(log, token, error)
                        if receipt.get('output_path'):
                            receipt['log_close_seconds'] = time.perf_counter()-closing
                    except Exception as exc:
                        if published_output_path(job) is not None:
                            _completion_warning(job, 'export_diagnostics', exc)
                        elif error is None:
                            raise
            finally:
                error = None        # the error holds this function, which must not hold the error
                if not nested:
                    receipt.pop('_receipt_active', None)
    return run


def published_output_path(job):
    receipt = job.completion_metadata
    path = receipt.get('output_path')
    if ('published_monotonic' in receipt and path
            and path == str(Path(job.output_path).resolve())):
        return Path(path)
    return None


def _completion_warning(job, observer, error):
    # Do not store arbitrary callback messages in the successful file receipt.
    job.completion_metadata.setdefault('completion_warnings', []).append({
        'observer': observer, 'exception_type': type(error).__name__})


def notify_after_publication(job, callback, *args):
    """Notify an observer without turning an already-published file into failure."""
    if callback is None:
        return
    try:
        callback(*args)
    except Exception as exc:
        if published_output_path(job) is None:
            raise
        _completion_warning(job, getattr(callback, '__name__', type(callback).__name__), exc)


def capture_source_versions(paths, check, *, allow_scan=True):
    """Pin the files used by the requested range, independently of the editable project."""
    from ..system.cache_identity import file_revision, checksum
    versions = {}
    for path in sorted(set(map(str, paths))):
        check()
        try:
            versions[path] = file_revision(path, allow_scan=allow_scan)
        except OSError:
            # A missing source can still be diagnosed by preflight, never adopted later.
            versions[path] = None
    return dict(files=versions, checksum=checksum(versions))


def verify_source_versions(job):
    from ..system.cache_identity import file_revision, checksum
    from .parallel_video_export import SourceChanged
    ctx = getattr(job, 'export_context', None) or {}
    if 'source_versions' not in ctx:
        return
    record = ctx['source_versions']
    try:
        files = record['files']
        if (isinstance(files, dict) and checksum(files) == record['checksum']
                and all(version and file_revision(path) == version for path, version in files.items())):
            return
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    raise SourceChanged('素材与送出时的快照不一致，已保留原成片。请核对素材后重新导出。')


def publish_output(staged, output, job, metadata, *, cancelled=None):
    """Publish the validated bytes and freeze elapsed time before any UI callback."""
    from .export_run_log import note_export
    note_export('publication_started', {'stage':'publish'})
    publication_started = time.perf_counter()
    output = Path(output).resolve()
    statistics = completion_statistics(staged, metadata)
    frozen = dict(metadata)
    frozen.update(statistics)
    frozen['encoding_statistics'] = {k: getattr(job, 'export_context', {}).get('media_progress', {}).get(k)
        for k in ('frame', 'fps', 'speed', 'out_time_us', 'out_time_ms')}
    from .export_bitrate import target_comparison
    frozen.update(target_comparison(job, metadata))
    frozen.update(output_path=str(output), format=dict(metadata.get('format', {}), filename=str(output)))
    if (getattr(job, 'export_context', None) or {}).get('raw_video_input'):
        from .video_export import wait_for_pcm
        wait_for_pcm(job)
    if cancelled and cancelled():
        raise InterruptedError('render cancelled before publication')
    if (getattr(job, 'export_context', None) or {}).get('output_collection_id'):
        # Bind the private bytes before the name becomes visible. Source
        # validation stays last even when a large file takes time to hash.
        from hashlib import sha256
        digest = sha256()
        with Path(staged).open('rb') as stream:
            while chunk := stream.read(1024 * 1024):
                if cancelled and cancelled():
                    raise InterruptedError('render cancelled before publication')
                digest.update(chunk)
        frozen['film_sha256'] = digest.hexdigest()
    verify_source_versions(job)
    overwrite = bool(job.overwrite_existing)
    from .finished_film import put_in_place
    put_in_place(staged, output, overwrite=overwrite, receipt=job.completion_metadata, cancelled=cancelled)
    published = time.monotonic()
    receipt = job.completion_metadata
    receipt.update(frozen)
    receipt.update(published_monotonic=published,
                   elapsed_seconds=max(0.0, published - receipt.get('started_monotonic', published)))
    receipt['publication_seconds'] = time.perf_counter() - publication_started
    # Only the job that actually published knows whether the selected GPU
    # or copy plan ran. The outer job can have an entirely different graph.
    try:
        from .render_coverage import published_coverage
        receipt['render_coverage'] = published_coverage(job, receipt)
    except Exception as exc:
        receipt['render_coverage'] = dict(coverage_error=type(exc).__name__)
    try:
        from .export_acceleration import record_outcome
        record_outcome(job)
    except (OSError,ValueError,TypeError,KeyError):
        pass  # Derived performance history cannot undo a published export.
    from .export_run_log import note_export
    note_export('output_published', dict(output_path=str(output), video_bitrate=frozen.get('video_bitrate'),
        audio_bitrate=frozen.get('audio_bitrate'), container_bitrate_bps=frozen.get('average_bitrate_bps'),
        requested_video_bitrate_bps=frozen.get('requested_video_bitrate_bps'),
        bitrate_target_met=frozen.get('bitrate_target_met')))
    if not overwrite and os.name != 'nt':
        notify_after_publication(job, Path(staged).unlink)


def output_validation_options(job):
    """Transient job controls; no saved project/settings contract changes."""
    from .audio_validation import output_tracks
    context = job.export_context
    graph = job.direct_video_graph or job.video_graph
    audio = context.get('expected_output_audio')
    if graph and graph.get('audio_mix') is not None:
        audio = bool(graph['audio_mix'])
    cuts = []
    if graph:
        origin = float(job.start_seconds or 0)
        cuts = [float(c[k])/1000-origin for t in graph.get('video_tracks', []) if t.get('enabled', True)
                for c in t.get('clips', []) if c.get('enabled', True)
                for k in ('timeline_in_ms', 'timeline_out_ms')]
    if job.settings.audio_codec == 'none':
        audio = False
    tracks = output_tracks(job, graph) if audio is not False else None
    if audio is None and tracks is not None:
        audio = bool(tracks)
    return dict(mode=context.get('validation_mode') or os.environ.get('TWOBYTEASR_EXPORT_VALIDATION', 'quick'),
        expected_audio=audio, expected_audio_tracks=tracks,
        cut_points=cuts)


def _check_cancelled(cancelled):
    if cancelled and cancelled():
        raise InterruptedError('render cancelled before publication')


def _checked_decode(command, path, *, cancelled, timeout, purpose, require_frames=True):
    """No unread pipes, cancellable bounded child lifetime, retained error context."""
    from .export_run_log import note_export
    from ..system.processes import stop_process_tree
    # Sample windows decode concurrently: each child owns its log/progress pair.
    unique = uuid.uuid4().hex[:8]
    log = path.with_suffix(path.suffix + f'.validation-{unique}.log')
    progress = path.with_suffix(path.suffix + f'.validation-{unique}.progress')
    _check_cancelled(cancelled)
    try:
        with log.open('wb') as stderr, progress.open('wb') as stdout:
            child = popen_hidden_subprocess(command, purpose=purpose, stdout=stdout, stderr=stderr)
            try:
                deadline = time.monotonic() + timeout
                while child.poll() is None:
                    _check_cancelled(cancelled)
                    if time.monotonic() > deadline:
                        raise RuntimeError('导出成片检查超时')
                    time.sleep(.02)
                _check_cancelled(cancelled)
                if child.returncode:
                    raise RuntimeError('导出成片解码检查失败：' + log.read_text(encoding='utf-8', errors='replace')[-1500:])
            finally:
                if child.poll() is None:
                    stop_process_tree(child)
        frames = [int(line.partition('=')[2]) for line in progress.read_text('utf-8', errors='replace').splitlines()
                  if line.startswith('frame=') and line.partition('=')[2].strip().isdigit()]
        if require_frames and not max(frames, default=0):
            raise RuntimeError('导出验证失败：视频检查区间没有可解码帧（可能已截断）')
        return max(frames, default=0)
    finally:
        from .finished_film import drop
        drop(log, progress)


def validation_windows(duration, fps=30, cut_points=()):
    """At most 24 short output intervals; each input gets a real demuxer seek."""
    length = min(.25, duration)
    points = {0., max(0., duration-length), *(duration*f for f in (.25, .5, .75))}
    cuts = sorted({float(p) for p in cut_points if 0 < float(p) < duration})
    # Keep both sides of representative cuts without O(number-of-clips) decodes.
    if len(cuts) > 9:
        cuts = [cuts[round(i*(len(cuts)-1)/8)] for i in range(9)]
    for cut in cuts:
        points.update((max(0., cut-length), cut))
    windows = []
    for start in sorted(points):
        start = min(max(0., start), max(0., duration-length))
        end = min(duration, start+length)
        if windows and start <= windows[-1][1] + 1e-6:
            windows[-1] = (windows[-1][0], max(end, windows[-1][1]))
        else:
            windows.append((start, end))
    return windows


def smart_windows(frames, rate, cuts):
    """Bound work per join, not the number of joins. Margins avoid float ties."""
    if frames < 1:
        raise RuntimeError('智能渲染缺少视频帧')
    positions = {0, frames, *(frames*i//4 for i in (1, 2, 3))}
    positions.update(math.ceil(float(c)*rate - 1e-7) for c in cuts if 0 < c < frames/rate)
    intervals = []
    for i in sorted(positions):
        # Offset each start and stop by a quarter frame to include exactly
        # [i-3, i+3), even if 1001/60000 cannot be represented as a decimal.
        first, stop = max(0, i-3), min(frames, i+3)
        start, end = max(0., (first-.25)/rate), (stop-.25)/rate
        if intervals and start <= intervals[-1][1]:
            intervals[-1] = intervals[-1][0], end
        else:
            intervals.append((start, end))
    return intervals


def validate_output(ffmpeg, path, *, duration=None, fps=None, cancelled=None, preview_path='',
                    mode='quick', expected_audio=None, cut_points=(), reuse_decoders=False, expected_audio_tracks=None):
    from contextlib import ExitStack
    with ExitStack() as resources:
        return _validate_output(ffmpeg,path,duration,fps,cancelled,preview_path,mode,expected_audio,cut_points,
                                resources,reuse_decoders,expected_audio_tracks)


def _validate_output(ffmpeg,path,duration,fps,cancelled,preview_path,mode,expected_audio,cut_points,resources,
                     reuse_decoders,expected_audio_tracks):
    """Inspect staged bytes before publication; quick sampling is never full proof."""
    from .export_run_log import note_export
    from fractions import Fraction
    if mode not in {'quick', 'full', 'smart'}:
        raise ValueError('validation mode must be quick, smart or full')
    started = time.perf_counter()
    note_export('validation_started', {'stage': 'validate', 'mode': mode})
    ffmpeg, path = Path(ffmpeg), Path(path)
    _check_cancelled(cancelled)
    from .av_validation import read_metadata, decode_sample, decode_indexed_anchors
    data = read_metadata(path,sample_index=True,resources=resources,cancelled=cancelled) if mode != 'full' else None
    sample_keys = data.pop('_sample_keys',[]) if data else []
    sample_mux = data.pop('_sample_mux',None) if data else None
    audio_clocks = data.pop('_audio_clocks', {}) if data else {}
    in_process = data is not None
    if not in_process:
        result = run_hidden_subprocess([str(ffmpeg.with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')),
            '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)],
            purpose='validate staged export metadata', capture_output=True, check=True, timeout=15)
        _check_cancelled(cancelled)
        data = json.loads(result.stdout)
    video = next((s for s in data.get('streams', []) if s.get('codec_type') == 'video'), None)
    if video is None:
        raise RuntimeError('导出验证失败：缺少视频流')
    audio = [s for s in data.get('streams', []) if s.get('codec_type') == 'audio']
    if expected_audio is True and not audio:
        raise RuntimeError('导出验证失败：缺少应有的音频流')
    if expected_audio is False and audio:
        raise RuntimeError('导出验证失败：禁用音频的成片仍含音频流')
    try:
        rate = positive_number(fps) or positive_number(Fraction(video.get('avg_frame_rate') or '0')) or 30
    except (ValueError, ZeroDivisionError, TypeError):
        rate = positive_number(fps) or 30
    tolerance = max(.05, 2/rate)
    stream_duration = positive_number(video.get('duration'))
    if duration and stream_duration and abs(stream_duration-duration) > tolerance:
        raise RuntimeError('导出验证失败：视频时长与工程范围不一致')
    if duration and fps and video.get('nb_frames') not in (None, 'N/A'):
        expected = round(duration*fps)
        if abs(int(video['nb_frames'])-expected) > 1:
            raise RuntimeError(f'导出验证失败：帧数 {video["nb_frames"]} 与范围 {expected} 不一致')
    # The fallback packet extent remains mandatory when stream metadata is absent.
    # Never substitute a longer audio/container duration for video presentation.
    from .export_bitrate import export_bitrate_measurements
    data.update(export_bitrate_measurements(ffmpeg, path, data, cancelled=cancelled, full_scan=mode == 'full'))
    measured = data.get('video_bitrate') or {}
    video_duration = positive_number(measured.get('duration_seconds')) or stream_duration
    if duration and video_duration and abs(video_duration-duration) > tolerance:
        raise RuntimeError(f'导出验证失败：视频实际时间轴时长 {video_duration:.3f} 秒，'
                           f'与工程范围 {duration:.3f} 秒不一致（可能存在速度异常），已停止发布')
    if video_duration is None:
        raise RuntimeError('导出验证失败：无法确认独立视频时间轴时长')
    audio_checks = []
    if expected_audio is True or (expected_audio is not False and expected_audio_tracks is not None):
        from .audio_validation import check_tracks
        audio_checks = check_tracks(ffmpeg, path, data.get('format', {}), audio, duration or video_duration,
                                    expected_audio_tracks, audio_clocks, cancelled)
    audio_ranges = {row['stream_index']: (Fraction(str(row['planned_start_seconds'])),
                                          Fraction(str(row['planned_end_seconds']))) for row in audio_checks}
    decode_started = time.perf_counter()
    windows = [(0., video_duration)] if mode == 'full' else validation_windows(video_duration, rate, cut_points)

    strict_rate = None
    if mode == 'smart':
        strict_rate = Fraction(video['avg_frame_rate'])
        frames = int(video.get('nb_frames') or 0)
        if (strict_rate <= 0 or abs(float(strict_rate)-rate)>1e-6 or
                abs(video_duration*float(strict_rate)-frames) > .001 or
                any(abs(float(s['start_time'])) > .001 for s in [video, *audio])):
            raise RuntimeError('智能渲染成片时钟与计划不符')
        windows = smart_windows(frames, float(strict_rate), cut_points)
        # Anchor decoding cannot check a displaced final B-frame. Require
        # actual presentation samples even when ffprobe supplied metadata.
        in_process, sample_keys, reuse_decoders = True, [], True
    requested_windows = windows
    if mode == 'quick' and in_process and cut_points and fps:
        cuts = sorted({float(c) for c in cut_points if 0<float(c)<video_duration})
        if len(cuts)>9:
            cuts = [cuts[round(i*(len(cuts)-1)/8)] for i in range(9)]
        split = []
        for start,end in windows:
            edges = [start]
            for cut in cuts:
                if cut-edges[-1] >= 1/rate-1e-8 and end-cut >= 1/rate-1e-8:
                    edges.append(cut)
            edges.append(end)
            split.extend(zip(edges,edges[1:]))
        windows = split

    workers = max(1,min(4,len(windows)))
    threads_per_decoder = max(1,min(8,(os.cpu_count() or 2)//workers))

    def decode_window(window):
        if in_process:
            return decode_sample(path, window, cancelled, max_threads=threads_per_decoder,
                                 strict_rate=strict_rate, audio_ranges=audio_ranges)
        start, end = window
        command = [str(ffmpeg), '-v', 'error', '-xerror', '-nostdin']
        if mode == 'quick':
            command += ['-ss', f'{start:.9f}']
        command += ['-i', str(path)]
        if mode == 'quick':
            command += ['-t', f'{end-start:.9f}']
        command += ['-map', '0:v:0', '-map', '0:a?', '-progress', 'pipe:1', '-nostats', '-f', 'null', '-']
        frames = _checked_decode(command, path, cancelled=cancelled,
            timeout=max(30, video_duration*2) if mode == 'full' else 30,
            purpose='complete staged export decode' if mode == 'full' else 'bounded staged export decode')
        return dict(start_seconds=start, end_seconds=end, decoded_video_frames=frames)

    # A poster is independent of integrity checking and has its own bounded input.
    preview_timing = {}

    def make_poster():
        at = time.perf_counter()
        command = [str(ffmpeg), '-v', 'error', '-nostdin', '-y', '-ss', '0', '-t', f'{min(3., video_duration):.9f}',
            '-i', str(path), '-map', '0:v:0', '-an', '-vf',
            r'scale=w=min(iw\,3840):h=-2:flags=lanczos,blackframe=amount=0:threshold=24,metadata=mode=select:key=lavfi.blackframe.pblack:value=95:function=less',
            '-frames:v', '1', '-c:v', 'mjpeg', '-pix_fmt', 'yuvj420p', '-q:v', '2', '-update', '1',
            '-progress', 'pipe:1', '-nostats', str(preview_path)]
        _checked_decode(command, path, cancelled=cancelled, timeout=30,
            purpose='bounded export completion poster', require_frames=False)
        preview_timing['seconds'] = time.perf_counter() - at

    # Bounded sample windows (and the poster) are independent short decodes;
    # one after another they cost seconds on every export.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='export-validation') as pool:
        poster = pool.submit(make_poster) if preview_path else None
        decoded = decode_indexed_anchors(sample_mux,sample_keys,windows,pool,cancelled,audio_ranges) if sample_keys else None
        anchored = decoded is not None
        if decoded is None and reuse_decoders and in_process and len(windows)>workers:
            from .av_validation import decode_sample_batch
            batches = [windows[i::workers] for i in range(workers)]
            def check_batch(batch):
                return decode_sample_batch(path,batch,cancelled,threads_per_decoder,
                                           strict_rate=strict_rate, audio_ranges=audio_ranges)
            decoded = sorted((row for rows in pool.map(check_batch,batches) for row in rows),
                             key=lambda row:row['start_seconds'])
        elif decoded is None:
            decoded = list(pool.map(decode_window, windows))
        decode_seconds = time.perf_counter() - decode_started
        if poster is not None:
            poster.result()
    interval_count = len(decoded)
    if requested_windows is not windows:
        compact = []
        for a,b in requested_windows:
            samples = [row for row in decoded if a<=row['start_seconds'] and row['end_seconds']<=b]
            compact.append(dict(start_seconds=a,end_seconds=b,samples=samples,
                                decoded_video_frames=sum(row['decoded_video_frames'] for row in samples)))
        decoded = compact
    preview_seconds = preview_timing.get('seconds', 0.)
    data['validation'] = dict(mode=mode, backend='pyav' if in_process else 'ffmpeg', full_decode=mode == 'full',
        audio_tracks=audio_checks,
        coverage='complete_video_and_audio_decode' if mode == 'full' else 'metadata_and_bounded_samples',
        sample_method=('all_join_frames' if strict_rate else
                       'covering_keyframe_and_successor' if anchored else 'interval_decode'),
        windows=decoded, sample_intervals=interval_count, decode_seconds=decode_seconds, preview_seconds=preview_seconds,
        bitrate_seconds=data.get('bitrate_measurement_seconds', 0.), seconds=time.perf_counter()-started)
    note_export('validation_finished', data['validation'])
    return data
