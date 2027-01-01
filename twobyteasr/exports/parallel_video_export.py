"""Opt-in NVENC video segments; concurrent continuous audio and atomic delivery.

Only the existing native ASS/direct-video graph is partitioned. Every boundary
is on its exact output frame grid. Subtitle timestamps stay in project time.
No persisted project/settings field or automatic hardware concurrency change.
"""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextvars import copy_context
from dataclasses import replace
from fractions import Fraction
import json
import math
import os
import shutil
from pathlib import Path
import tempfile
import threading
import time
from .export_resources import let_go
from .export_scratch import scratch_folder

from ..system.processes import CommandLineTooLong

from .cut_frames import HALF, frame_count


class SourceChanged(RuntimeError):
    """An immutable input changed. Retrying could publish different content."""


class SplitSegmentMismatch(CommandLineTooLong):
    """Ranges that cannot be joined; the film needs a route that opens its clips one by one."""


class NativeSegmentMismatch(RuntimeError):
    """Separate native encoders produced incompatible headers."""


def requested_segments(job):
    raw = job.export_context.get('parallel_segments', os.environ.get('TWOBYTEASR_EXPORT_SEGMENTS', '0'))
    try:
        return 0 if str(raw).lower()=='auto' else max(0, min(6, int(raw)))
    except (ValueError, TypeError):
        return 1


def parallel_native_supported(job, ffmpeg_path=None):
    from .parallel_export_policy import parallel_decision
    decision = parallel_decision(job,ffmpeg_path)
    job.export_context['parallel_decision'] = decision
    job.completion_metadata['parallel_selection'] = decision
    job.completion_metadata['parallel_segments'] = decision['segments']
    from .export_run_log import note_export
    note_export('parallel_selection', decision)
    return decision['segments'] > 1


def frame_partitions(duration, fps, count=2):
    rate = Fraction(str(fps)).limit_denominator(100100)
    frames = frame_count(duration, rate)
    count = min(count, frames)
    return [(i*frames//count, (i+1)*frames//count) for i in range(count)]


def effect_partitions(job, rate, workers):
    spec = job.export_context.get('native_windows') or {}
    parts = frame_partitions(job.duration_seconds, rate, workers)
    if spec.get('runs'):
        runs = spec['runs']
        slots = [max(1,math.ceil((b-a)/8192)) for a,b,_ in runs]
        while sum(slots)<workers:
            best = max(range(len(runs)),key=lambda i:(runs[i][1]-runs[i][0])/slots[i])
            if runs[best][1]-runs[best][0]<=slots[best]: break
            slots[best]+=1
        return [(a+j*(b-a)//n,a+(j+1)*(b-a)//n)
                for (a,b,_),n in zip(runs,slots) for j in range(n)]
    mask = spec.get('mask')
    if not mask or len(parts) < 2:
        return parts
    frames = parts[-1][1]
    origin = Fraction(str(job.start_seconds or 0)) + spec['offset']
    edges = {math.ceil((Fraction(mask[key],1000)-HALF-origin)*rate) for key in ('start_ms','end_ms')}
    internal = sorted(edge for edge in edges if 0 < edge < frames)
    if len(internal) >= workers:
        internal = [min(internal,key=lambda point: abs(point-frames/2))]
    boundaries = [0,*internal,frames]
    while len(boundaries) <= len(parts):
        a,b = max(zip(boundaries,boundaries[1:]),key=lambda pair:pair[1]-pair[0])
        boundaries.append((a+b)//2)
        boundaries.sort()
    return list(zip(boundaries,boundaries[1:]))


def reserved_moov_bytes(duration, fps, sample_rate=48000, audio_streams=1):
    """Bounded room for sample tables at the front, without rewriting the mdat.

    64 bytes per possible video/audio packet plus 1 MiB metadata headroom is
    conservative for our single mixed audio stream. Very large jobs keep the
    established faststart path. A rare undersized header retries faststart.
    """
    packets = math.ceil(duration*fps) + math.ceil(duration*sample_rate/960)*audio_streams + 16
    size = math.ceil((packets*64 + 1024**2)/1024**2)*1024**2
    return size if duration >= 60 and size <= 128*1024**2 else 0


def release_private_media(path, role, reason):
    """Early release is optional; a transient Windows reader must not fail QA."""
    from .export_run_log import note_export
    try:
        size = path.stat().st_size
        path.unlink()
        note_export('temporary_media_released', dict(role=role, bytes=size, reason=reason))
        return True
    except OSError as error:
        note_export('temporary_media_release_deferred', dict(role=role,
            reason='private-directory cleanup will retry', error_type=type(error).__name__))
        return False


def _segment_metadata(ffmpeg, path, frames, rate, cancelled, *, opened=None):
    from .export_validation import _check_cancelled
    from ..system.processes import run_hidden_subprocess
    _check_cancelled(cancelled)
    from .av_validation import read_metadata
    data = read_metadata(path,segment=True,opened=opened)
    if data is None:
        result = run_hidden_subprocess([str(Path(ffmpeg).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')),
            '-v','error','-select_streams','v:0','-show_streams','-of','json',str(path)],
            purpose='parallel encoded segment metadata', capture_output=True, check=True, timeout=15)
        _check_cancelled(cancelled)
        streams = json.loads(result.stdout).get('streams', [])
    else:
        streams = [row for row in data['streams'] if row['codec_type']=='video']
    _check_cancelled(cancelled)
    if not streams or int(streams[0].get('nb_frames') or 0) != frames:
        raise RuntimeError(f"并行导出分段帧数不完整（应有 {frames}，实有 {streams[0].get('nb_frames') if streams else 0}），已停止发布")
    stream = streams[0]
    if abs(float(stream.get('duration') or 0)-float(Fraction(frames)/rate)) > max(.05, 1/float(rate)):
        raise RuntimeError('并行导出分段时长不正确，已停止发布')
    return {k: stream.get(k) for k in ('codec_name','profile','level','pix_fmt','width','height',
        'sample_aspect_ratio','avg_frame_rate','time_base','color_range','color_space',
        'color_transfer','color_primaries','chroma_location','parameters')}


def _movie_clock(rate):
    # Use an integral tick for both a video frame and a 48 kHz audio
    # sample, including exact decimal menu rates and 1001-based clocks.
    from .transition_cuda import RATES
    return math.lcm(48000, Fraction(rate).numerator) if rate in RATES else None


def _join_video_packets(files, parts, rate, target, reserve, cancelled, opened, audio=None, report=None):
    """Remux independently encoded segments, preserving the exact presentation grid."""
    import av
    from .export_validation import _check_cancelled
    options = {'moov_size':str(reserve)} if reserve else {'movflags':'+faststart'}
    if clock := _movie_clock(rate):
        options['movie_timescale'] = str(clock)
    writer = None
    from contextlib import ExitStack
    with ExitStack() as stack:
        output = stack.enter_context(av.open(str(target),'w',options=options))
        audio_writer = audio_stream = pending = None
        if audio:
            mux = stack.enter_context(av.open(str(audio['path'])))
            if len(mux.streams)!=1 or not mux.streams.audio or audio['mode']!='continuous_encode':
                raise ValueError('use FFmpeg for non-continuous audio')
            audio_stream = mux.streams.audio[0]
            if audio_stream.codec_context.name!='aac' or audio_stream.start_time!=0:
                raise ValueError('unsupported audio edit list')
            packets = (p for p in mux.demux(audio_stream) if p.size)
            pending = next(packets,None)
            if pending is None:
                raise ValueError('missing continuous audio')
        def write_audio():
            nonlocal pending
            _check_cancelled(cancelled)
            if pending.pts is None or pending.dts is None:
                raise ValueError('missing audio clock')
            pending.stream = audio_writer
            output.mux(pending)
            pending = next(packets,None)
        for path,(first,last) in zip(files,parts):
            with (opened.pop(path,None) or av.open(str(path))) as source:
                video = source.streams.video[0]
                if writer is None:
                    writer = output.add_stream_from_template(video)
                    writer.time_base = video.time_base
                    if audio_stream is not None:
                        audio_writer = output.add_stream_from_template(audio_stream)
                        audio_writer.time_base = audio_stream.time_base
                shift = Fraction(first,1)/rate/video.time_base
                if shift.denominator!=1 or video.start_time!=0:
                    raise ValueError('non-integral packet clock')
                ticks = int(shift)
                count = 0
                for packet in source.demux(video):
                    if packet.dts is None or packet.pts is None:
                        if packet.size:
                            raise ValueError('missing segment timestamp')
                        continue
                    if count%32==0:
                        _check_cancelled(cancelled)
                        if report: report(first+count)
                    packet.pts += ticks
                    packet.dts += ticks
                    if pending is not None:
                        stamp = packet.dts * video.time_base
                        while pending is not None and pending.dts is not None and pending.dts*audio_stream.time_base<=stamp:
                            write_audio()
                    packet.stream = writer
                    output.mux(packet)
                    count+=1
                if count!=last-first:
                    raise ValueError('segment packet count differs from the frame grid')
        while pending is not None:
            write_audio()


def session_exhausted(error):
    """Identify device allocation failures, never media or output errors."""
    if isinstance(error, (InterruptedError, NativeSegmentMismatch)):
        return False
    evidence = getattr(error, 'evidence', {})
    if evidence.get('category') in {'output_io', 'input_media', 'audio_mux'}:
        return False
    text = ' '.join(map(str, (error, evidence.get('first_errors', ''), getattr(error, 'log', '')))).lower()
    if any(marker in text for marker in (
            'unsupported device', 'invalid version', 'no capable devices', 'invalid data',
            'corrupt decoded frame', 'error during demuxing', 'no space left', 'permission denied')):
        return False
    from . import export_memory
    if export_memory.enabled() and export_memory.ran_out(error):
        return True      # main memory: one lane fewer helps there as well
    return any(marker in text for marker in (
        'openencodesessionex failed', 'too many concurrent sessions', 'no free encode sessions',
        'out of memory (10)', 'cuda_error_out_of_memory', 'nv_enc_err_out_of_memory',
        'cuda error: out of memory', 'vk_error_out_of_device_memory'))


FAULTS = 2          # attempts after a failure that was not a shortage; a third one means it is no accident


def card_fault(error):
    """The card, its driver or the frame loop failed. Another attempt may pass; a full disk or a changed source would not."""
    from .cuda_effect_route import DISK, Unsupported
    from .export_media import ExportMediaError
    if (not getattr(error, 'from_card_lanes', False)
            or isinstance(error, (InterruptedError, SourceChanged, NativeSegmentMismatch, Unsupported, ExportMediaError, FileNotFoundError))
            or isinstance(error, ValueError) and getattr(error, 'errno', None) is None     # ours; NVENC's "invalid argument" is one too
            or getattr(error, 'evidence', None) or getattr(error, 'errno', None) in DISK):
        return False
    text = str(error).lower()
    return not any(marker in text for marker in ('invalid data', 'no space left', 'permission denied', 'unsupported device', 'no capable devices', 'invalid version'))


def opening_failure(error):
    return session_exhausted(error) or bool(getattr(error, 'while_opening', False) and card_fault(error))


def lane_step(error, lanes, static, faults, own=None):
    """The next, smaller attempt of a static caption export as ``(lanes, shared loop)``, or None to leave this route. ``own``: whether
    lanes on their own are switched on (keyframe films have a switch of their own).

    A shortage of sessions or memory gives up one lane at a time, and so does a lane that failed before its first picture, which
    costs next to nothing. Any other failure of the card gives up one lane once. The shared loop of earlier versions gets the
    last attempt: it opens one decoder per lane and waits for each picture, so it needs less of everything."""
    from .static_caption_lanes import enabled
    shared = bool(static.get('shared_loop'))
    own = enabled() if own is None else own
    if opening_failure(error):
        return (lanes-1, shared) if lanes > 1 else (1, True) if own and not shared else None
    if not card_fault(error) or faults >= FAULTS or shared or not own:
        return None
    if faults == 0 and lanes > 1:
        return lanes-1, False
    return min(lanes, 2), True


def render_parallel_native(ffmpeg, job, *, progress=None, cancelled=None, trace=None):
    """Give up one lane after a shortage or a passing fault, once every worker of the previous attempt has closed."""
    from .export_run_log import note_export
    context = job.export_context
    selection = context.get('parallel_decision', {})
    native = context.get('native_windows') or {}
    first_sources = []
    static = context.get('static_cuda')
    aligned_cuts = bool(native.get('cut_parallel'))
    graph = job.direct_video_graph or {}
    width = job.settings.width or native.get('width') or graph.get('width') or 0
    height = job.settings.height or native.get('height') or graph.get('height') or 0
    # Everything else has a single-session encode of its own, which its caller starts (``studio_render``).
    alone = bool(aligned_cuts or native.get('windows') or static or context.get('transition_cuda') or width * height >= 3840 * 2160)
    if aligned_cuts:
        from .cut_sessions import admit
        ceiling = int(selection.get('segments', 1))
        active = admit(ffmpeg, job, ceiling, cancelled)
        selection.update(segments=active, probed_ceiling=ceiling,
                         verified_sessions=None if native.get('live_admission') else active)
        job.completion_metadata.update(parallel_selection=selection, parallel_segments=active)
    faults = 0
    while True:
        try:
            return _render_segments(ffmpeg, job, progress=progress, cancelled=cancelled, trace=trace,
                                    first_sources=first_sources)
        except Exception as exc:
            lanes = int(selection.get('segments') or 1)
            if (not job.settings.encoder.endswith('_nvenc') or job.completion_metadata.get('published_monotonic')
                    or (cancelled and cancelled())):
                raise
            shortage = session_exhausted(exc)
            if static and 'count' in static:
                step = lane_step(exc, lanes, static, faults)
                if step is None:
                    raise
                lanes, static['shared_loop'] = step
                faults += not opening_failure(exc)
            elif shortage and lanes > (1 if alone else 2):
                lanes -= 1
            else:
                raise
            let_go(exc)         # the next attempt starts on a card this one has left
            if aligned_cuts:
                job.completion_metadata.setdefault('cut_backoff', []).append(lanes)
            note_export('parallel_retry', dict(segments=lanes, reason='device memory or session pressure' if shortage else 'card failure',
                                               shared_loop=bool((static or {}).get('shared_loop')), error=str(exc)[:500]))
            selection.update(segments=lanes, reason='reduced concurrency after device allocation failure' if shortage else 'another attempt after a card failure')
            job.completion_metadata.update(parallel_selection=selection, parallel_segments=lanes)
            job.completion_metadata.setdefault('lane_retries', []).append(dict(segments=lanes, shortage=shortage))
            if static:
                static['workers'] = lanes
                job.completion_metadata.setdefault('caption_route', {})['segments'] = lanes
            if progress:
                from ..i18n import tr
                progress({'notice': tr('显卡资源不足，改用 {count} 路重试。', count=lanes) if shortage
                          else tr('显卡合成中断，改用 {count} 路重试。', count=lanes), 'fallback': str(lanes)})


def _render_segments(ffmpeg, job, *, first_sources, progress=None, cancelled=None, trace=None):
    from .studio_render import build_render_command, export_progress, media_has_audio, select_encoder
    from ..rendering.advanced_renderer import _run_streaming_process
    from .export_validation import (validate_output, output_validation_options, publish_output,
                                    notify_after_publication, _check_cancelled)
    from .export_failure import ffmpeg_failure
    from .export_run_log import note_export
    from .export_performance import export_phase
    if 'expected_output_audio' not in job.export_context:
        job.export_context['expected_output_audio'] = job.settings.audio_codec != 'none' and (
            bool(job.direct_video_graph['audio_mix']) if job.direct_video_graph else media_has_audio(ffmpeg, job.media_path))
    output = Path(job.output_path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    rate = Fraction(str(job.settings.fps)).limit_denominator(100100)
    workers = int((job.export_context.get('parallel_decision') or {}).get('segments') or requested_segments(job) or 1)
    native = job.export_context.get('native_windows') or {}
    static = job.export_context.get('static_cuda')
    windows = native.get('windows')
    if windows:
        from .roughcut_windows import encoding_batches
        if native.get('cut_parallel'):
            from .cut_sessions import partitions
            windows = partitions(windows, workers, resident=bool(native.get('cut_blends')))
            job.completion_metadata['cut_partitions'] = list(windows)
        else:
            windows = encoding_batches(windows,workers,inline_raster=not job.ass_path)
    parts = list(windows) if windows else effect_partitions(job, rate, workers)
    transition_cuda = job.export_context.get('transition_cuda')
    if transition_cuda:
        from .transition_cuda import partitions
        parts = partitions(transition_cuda, workers)
    smart = job.export_context.get('smart_gop')
    if smart:
        from .smart_gop import copy_run
        parts = [(span.first,span.stop) for span in smart['spans']]
    if static and 'count' in static:
        from .static_caption_lanes import partitions
        parts = partitions(static, workers)
    split = bool(job.export_context.get('_split_command')) and not (windows or transition_cuda or smart or static)
    if split:
        # The clips of the whole film do not fit one command line.
        from .command_budget import split_ranges
        planned = (job.export_context.get('parallel_decision') or {}).get('split_ranges')
        parts = list(planned) if planned else split_ranges(job, parts)
    batched = job.export_context.get('_batched_ranges')
    if batched:
        parts = list(batched)      # one after another: see export_memory
    delta = job.export_context.get('_delta_index')
    if delta:
        if delta.journal is None:
            raise ValueError('请选择输出文件后重新规划导出')
        delta.journal.start_attempt()
        delta.restored.clear()
        delta.hits.clear()
        parts = delta.parts
        if progress:
            progress(export_progress('prepare_project', stage_label='核对断点', message='核对素材、字幕和已完成段…',
                                     **delta.journal.progress()))
    sources = ({str(Path(job.media_path).resolve())}
               if job.media_path and Path(job.media_path).is_file() else set())
    if static and job.composition_resolved:
        # The range-local PCM file may still be growing. Guard the original
        # recording rather than treating an owned scratch file as input.
        from .video_export import composed_stream_feeder, check_raster_sources
        feed = composed_stream_feeder(job)
        check_raster_sources(feed)
        sources = {cut.path for cut in static['source_windows']}
        sources.update(feed.sources)
    if job.direct_video_graph:
        from .render_inputs import render_inputs
        active = render_inputs(job.direct_video_graph, job)
        sources = set(active.picture | active.audio)
        if delta:
            sources.update(delta.media_files)
        sources.update({str(Path(name).resolve()) for name in sources})

    def source_identity():
        from ..system.cache_identity import file_revision
        records = []
        versions = []
        try:
            for path in sorted(sources):
                _check_cancelled(cancelled)
                stat = Path(path).stat()
                records.append((path, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns))
                versions.append(file_revision(path))
        except InterruptedError:
            raise
        except OSError as exc:
            raise SourceChanged('导出时无法核对源文件，已停止发布') from exc
        return records, versions
    static_graph = static or job.export_context.get('static_cpu') or job.export_context.get('static_ffmpeg')
    caption = smart.get('caption_identity') if smart else None
    if caption:
        sources.add(caption[0])
    snapshot = source_identity()
    original_sources = snapshot[0]
    if caption and not any((path, size, stamp) == caption for path, _, _, size, stamp in original_sources):
        raise SourceChanged('预检后字幕文件已改变，已停止发布')
    if static and job.composition_resolved:
        observed = {path:(dev,ino,size,stamp) for path,dev,ino,size,stamp in original_sources}
        if any(observed.get(c.path) != c.identity for c in static['source_windows']):
            raise SourceChanged('预检后录像已改变，已停止发布')
    if transition_cuda:
        observed = {path:(dev,ino,size,stamp) for path,dev,ino,size,stamp in original_sources}
        revisions = dict(zip((row[0] for row in original_sources), snapshot[1]))
        if (any(observed.get(path)!=value for path,value in transition_cuda['identities'].items())
                or any(revisions.get(path) != value for path, value in transition_cuda.get('versions', {}).items())):
            raise SourceChanged('源素材在 CUDA 时间窗建立后已改变，已停止发布')
    if smart and not any(Path(path)==smart['path'] and (size,stamp)==smart['identity']
                         for path,_,_,size,stamp in original_sources):
        raise SourceChanged('源视频与已验证设置的版本不一致，已停止发布')
    if not first_sources:
        first_sources.append(snapshot)
    elif snapshot != first_sources[0]:
        raise SourceChanged('导出期间源媒体已改变，已停止发布')
    if windows:
        from .native_frame_windows import NativeRouteUnavailable
        identities = {str(Path(path).resolve()):value for path,value in native['identities'].items()}
        observed = {path:(size,mtime) for path,_,_,size,mtime in original_sources}
        if any(observed.get(path) != identity for path,identity in identities.items()):
            raise NativeRouteUnavailable('media changed since native window planning')
    stopped = threading.Event()
    def stop_requested():
        return stopped.is_set() or bool(cancelled and cancelled())
    from .export_preview import preview_enabled
    live_preview = preview_enabled(job)
    note_export('export_route', dict(route=('smart_gop' if smart else 'transition_cuda' if transition_cuda else 'static_cuda' if static else 'static_ffmpeg_cuda' if job.export_context.get('static_ffmpeg')
                              else 'static_cpu' if static_graph else 'split_command' if split else 'parallel_native'), segments=workers,
        reason='too many clips for one command line; exact frame ranges' if split else (job.export_context.get('parallel_decision') or {}).get('reason') or 'explicit selection; exact frame ranges; continuous audio overlaps video',
        frame_partitions=parts, live_preview='first segment' if live_preview else 'completion poster only'))
    # The page shows the first segment's sampled frames on every parallel route. (Until 2026-12-08 only
    # the GPU window route did: a resized output, or a source that is not an MP4 on a local disk, left the
    # picture empty for the whole encode.) A queued job has no page and no callback.
    # Warm the selected encoder's probe once before workers compete for it.
    encoder = job.settings.encoder if job.export_context.get('native_windows') else select_encoder(ffmpeg, job.settings)
    if progress and workers > 1:
        progress(dict(video_encoder=encoder, video_lanes=min(workers, len(parts)),
            notice='并行编码已启用：视频分成几段同时压制，画面显示的是第一段。' if live_preview else '并行编码已启用，完成后显示成片预览。'))
    from contextlib import ExitStack, closing
    with ExitStack() as resources:
        folder = resources.enter_context(scratch_folder('.parallel-video-', output.parent))
        preview = None
        if live_preview and not static and not native.get('cut_blends'):
            from .export_preview import ExportPreview
            # The picture is segment 1 only while the page's bar and subtitle list count every segment: say so.
            preview = resources.enter_context(closing(ExportPreview(job.preview_callback, job.start_seconds or 0,
                job=job, warning=(lambda message: progress({'notice':message})) if progress else None,
                phase=f'第 1 段画面（共 {len(parts)} 段{"依次" if batched else "同时"}压制）' if len(parts) > 1 else '已烧录字幕')))
        folder = Path(folder)
        files = [folder/f'segment-{i:03}.mp4' for i in range(len(parts))]
        counts, lock = [0]*len(parts), threading.Lock()
        from .parallel_audio_export import continuous_audio_command, audio_source_staging_plan, staged_audio_matches
        def prepare_audio_inputs():
            with export_phase('continuous_audio_filtergraph'):
                audio = continuous_audio_command(ffmpeg, job, folder)
            from .command_budget import HEADROOM, graph_in_file, too_long
            if audio and too_long(audio['command'], headroom=HEADROOM):
                audio['command'] = graph_in_file(audio['command'], folder, 'continuous-audio')
                if job.direct_video_graph and too_long(audio['command'], headroom=HEADROOM):
                    from .audio_batches import grouped_layers
                    graph = dict(job.direct_video_graph, audio_mix=grouped_layers(ffmpeg, job,
                        job.direct_video_graph['audio_mix'], folder, cancelled=stop_requested))
                    audio = continuous_audio_command(ffmpeg, replace(job, direct_video_graph=graph), folder)
                    audio['command'] = graph_in_file(audio['command'], folder, 'continuous-audio')
            if delta and audio and delta.restore('audio', audio['path']):
                from .export_checkpoints import check_audio
                check_audio(audio['path'], job.duration_seconds)
                delta.commit('audio', audio['path'])
                audio['mode'] = 'verified_packet_copy'
                return audio, None, 0
            staging, source_decision = audio_source_staging_plan(ffmpeg, job, audio, folder)
            note_export('parallel_audio_source_selection', source_decision)
            source_bytes = 0
            if staging:
                _check_cancelled(cancelled)
                if progress: progress(export_progress('prepare_project', message='准备独立连续音轨…', indeterminate=True))
                if trace: trace('parallel_audio_source_command', staging['command'])
                with export_phase('parallel_audio_source_staging', codec='AAC stream copy', overlaps='before video starts'):
                    code, logs = _run_streaming_process(staging['command'], cancelled=stop_requested,
                        purpose='parallel export audio source staging')
                    if code: raise ffmpeg_failure(code, logs, encoder=job.settings.encoder, fps=float(rate))
                    _check_cancelled(cancelled)
                    if staged_audio_matches(ffmpeg, staging):
                        audio['command'][audio['command'].index('-i')+1] = str(staging['path'])
                        source_bytes = staging['path'].stat().st_size
                    else:
                        source_decision.update(enabled=False, reason='staged stream clock/format differs; retain original mix input')
                        staging['path'].unlink(missing_ok=True)
                        note_export('parallel_audio_source_fallback', source_decision)
                job.completion_metadata['parallel_audio_source'] = dict(source_decision, bytes=source_bytes)
            return audio, staging, source_bytes

        owned_workers = bool(delta or windows or transition_cuda or smart or split)
        if owned_workers:
            audio, staging, source_bytes = None, None, 0
        else:
            audio, staging, source_bytes = prepare_audio_inputs()
        from .export_progress import rising
        finishing = rising(progress)
        audio_seconds = [0.]
        def audio_line(value):
            key, _, raw = value.strip().partition('=')
            if key == 'out_time_us' and raw.isdigit():
                audio_seconds[0] = int(raw)/1e6
        def encode_audio():
            nonlocal audio, staging, source_bytes
            if owned_workers:
                audio, staging, source_bytes = prepare_audio_inputs()
            if audio is None: return
            if delta and 'audio' in delta.hits:
                job.completion_metadata['parallel_audio'] = dict(mode=audio['mode'], codec=audio['codec'])
                return
            if static and job.composition_resolved:
                from .video_export import wait_for_pcm
                wait_for_pcm(job, cancelled=stop_requested)
            detail = dict(mode=audio['mode'], codec=audio['codec'], reason=audio['reason'])
            note_export('parallel_audio_selection', detail)
            if trace: trace('parallel_audio_command', audio['command'])
            with export_phase('parallel_continuous_audio', overlaps='video segment encoding', **detail):
                code, logs = _run_streaming_process(audio['command'], cancelled=stop_requested, on_line=audio_line,
                    purpose='parallel export continuous audio')
            if code: raise ffmpeg_failure(code, logs, encoder=job.settings.encoder, fps=float(rate))
            if not audio['path'].is_file() or audio['path'].stat().st_size <= 0:
                raise RuntimeError('连续音频未生成，已停止发布')
            if delta:
                from .export_checkpoints import check_audio
                check_audio(audio['path'], job.duration_seconds)
                delta.commit('audio', audio['path'])
            job.completion_metadata['parallel_audio'] = detail
            if staging and staging['path'].exists():
                release_private_media(staging['path'], 'audio_source',
                    'continuous audio closed; final mux reads only encoded audio')
        # A successful read of each private MP4 already owns a demuxer at its
        # first packet. Move that handle to the joiner after the workers stop.
        opened_segments = {}
        def close_segments():
            while opened_segments:
                _,stream = opened_segments.popitem()
                stream.close()
        resources.callback(close_segments)
        audio_expected = job.export_context['expected_output_audio'] if owned_workers else bool(audio)
        packet_join = bool((transition_cuda or split or (native and (not audio_expected or windows))) and job.settings.container in {'mp4','mov'})

        if native.get('cut_parallel'):
            packet_join = False
        def make_part(i, recovery=False):
            first, last = parts[i]
            part = replace(job, output_path=str(files[i]),
                start_seconds=float(Fraction(str(job.start_seconds or 0))+Fraction(first)/rate),
                duration_seconds=float(Fraction(last-first)/rate),
                settings=replace(job.settings, audio_codec='none', container='mp4'),
                completion_metadata={}, completion_preview_path='', preview_callback=None, preview_url='',
                export_context=dict(job.export_context, parallel_segments=1,
                    _workers=workers, _native_count=last-first, _static_first=first,
                    _parallel_timeline=(str(job.start_seconds or 0), first, parts[-1][1]),
                    _native_start=str(Fraction(str(job.start_seconds or 0))+Fraction(first)/rate)))
            if transition_cuda:
                from .transition_cuda import interval_job
                part = interval_job(part, first, last)
            if i == 0 and preview and not recovery:
                part = replace(part, preview_url=preview.url)
            return part

        def build_segment_command(part):
            if stop_requested():
                raise InterruptedError('已取消分段编码')
            command = build_render_command(ffmpeg, part, selected_encoder=encoder)
            if delta and encoder == "libx264" and delta.x264_params:
                # FFmpeg scopes codec options to the next output. A visible
                # preview adds a second, rawvideo output after the MP4.
                output = command.index(str(Path(part.output_path).resolve()))
                command[output:output] = ["-x264-params", delta.x264_params]
            if job.export_context.get('diagnostic_filters'):
                command[command.index('-loglevel')+1] = 'level+verbose'
                command.insert(1, '-benchmark')
            # These private segments are read only after successful close.
            # Moving each segment's moov to its head wastes another full copy.
            if '-movflags' in command:
                at = command.index('-movflags')
                if command[at+1] == '+faststart':del command[at:at+2]
            return command

        fallback_counts = [0] * len(parts)
        puppet_counts = [0] * len(parts)

        def restore_delta_part(i, first, last):
            if not delta.restore(i, files[i]):
                return False
            if trace:
                trace('delta_packet_copy', dict(segment=i, first=first, stop=last))
            return True

        def encode(i,recovery=False):
            if delta and stop_requested():
                raise InterruptedError('已停止分段编码')
            first,last=parts[i]
            if delta and not recovery and not delta.commands and restore_delta_part(i, first, last):
                return check_segment(i)
            if smart and (source_frame := smart['spans'][i].source) is not None:
                with export_phase('smart_gop_packet_copy', first_frame=first, last_frame=last):
                    copy_run(smart['path'], files[i], source_frame, last-first, rate, stop_requested)
                return check_segment(i,recovery)
            part=make_part(i,recovery)
            if (part.export_context.get('effect_stream') or {}).get('sliceable'):
                from .effect_stream import section_stream
                with section_stream(part,first,last,stop_requested) as local:
                    return encode_part(local,i,first,last,recovery)
            if windows:
                from .roughcut_windows import prepared_part
                with tempfile.TemporaryDirectory(dir=folder, ignore_cleanup_errors=True) as private:
                    with prepared_part(part, windows[first,last], native['graph'], private,
                                       ffmpeg, stop_requested) as local:
                        return encode_part(local,i,first,last,recovery)
            return encode_part(part,i,first,last,recovery)

        def encode_part(part,i,first,last,recovery):
            command=build_segment_command(part)
            if delta and delta.commands and not recovery:
                delta.bind_command(i, part, command)
                if restore_delta_part(i, first, last):
                    return check_segment(i)
            def line(value):
                key, separator, raw = value.partition('=')
                if separator and key == 'frame':
                    with lock:counts[i] = min(last-first, max(counts[i], int(raw.strip() or 0)))
            if trace: trace('parallel_video_command', dict(segment=i, command=command))
            with export_phase('parallel_video_segment', segment=i, first_frame=first, last_frame=last,
                              recovery=recovery):
                feeder = part.export_context.get('_matte_feeder')
                if part.export_context.get('raw_video_input') or part.export_context.get('effect_stream'):
                    from .video_export import composed_stream_feeder
                    feeder = composed_stream_feeder(part)
                code, logs = _run_streaming_process(command, on_line=line, cancelled=stop_requested,
                                                   purpose='ffmpeg studio render', stdin_feeder=feeder)
            if code:
                error = ffmpeg_failure(code, logs, encoder=job.settings.encoder, fps=float(rate))
                local = part.export_context.get('native_windows')
                if windows and local and local.get('device_key') and not stop_requested() and not session_exhausted(error):
                    from .native_frame_windows import remember_device_failure
                    remember_device_failure(local,error)
                raise error
            if (part.export_context.get('native_windows') or {}).get('shader_gpu'):
                from .gpu_window_command import check_shader_result
                check_shader_result(logs)
            checked = check_segment(i,recovery)
            fallback_counts[i] = int(part.completion_metadata.get("picture_fallback_frames", 0))
            puppet_counts[i] = int(part.completion_metadata.get("puppet_fallback_frames", 0))
            return checked

        def check_segment(i,recovery=False):
            first,last=parts[i]
            source = None
            if packet_join and len(parts) <= workers and not recovery:
                try:
                    import av
                    source = av.open(str(files[i]),timeout=10)
                except (ImportError,OSError,ValueError):
                    pass  # The shared metadata reader can fall back to ffprobe.
                if source is not None:
                    with lock:
                        opened_segments[files[i]] = source
            metadata = _segment_metadata(ffmpeg,files[i],last-first,rate,stop_requested,opened=source)
            if delta and not recovery:
                from .export_checkpoints import check_video
                check_video(files[i], metadata, last-first, rate)
                delta.commit(i, files[i])
                if trace:
                    trace('segment_committed', dict(segment=i, first=first, stop=last,
                                                     **delta.journal.progress()))
            with lock:counts[i] = last-first
            return metadata
        native=job.export_context.get('native_windows') or {}
        shared_device=(not windows and not native.get('shader_gpu') and native.get('regular') and not native.get('mask') and not native.get('geometry')
                       and not job.ass_path and not preview
                       and not job.export_context.get('diagnostic_filters'))

        shared_shader = (native.get('shader_gpu') and not windows and not preview and
                         len(parts) == workers and len(parts) <= 4)
        def encode_shared_shader():
            from .gpu_parallel_command import shared_effect_command
            command = shared_effect_command([build_segment_command(make_part(i)) for i in range(len(parts))],
                                            report_packets=progress is not None)
            if trace: trace('parallel_video_command',dict(segments=len(parts),command=command))
            def progress_line(line):
                key,_,raw = line.partition('=')
                if key.startswith('fx') and key[2:].isdigit() and raw.isdigit():
                    index=int(key[2:])
                    if index<len(parts):
                        with lock: counts[index]=min(parts[index][1]-parts[index][0],max(counts[index],int(raw)+1))
            code,logs=_run_streaming_process(command,on_line=progress_line,cancelled=stop_requested,
                                             purpose='ffmpeg shared GPU effect windows')
            if code: raise ffmpeg_failure(code,logs,encoder=encoder,fps=float(rate))
            from .gpu_window_command import check_shader_result
            check_shader_result(logs)
            return [check_segment(i) for i in range(len(parts))]

        def encode_static():
            from .static_caption_cuda import encode as encode_pngs
            def report(payload):
                with lock:
                    total = int(payload['frame'])
                    for i, (first, last) in enumerate(parts):
                        # Encoder threads can return callbacks out of order.
                        counts[i] = max(counts[i], min(last-first, total-first))
            try:
                stats = encode_pngs(job, static, files, stop_requested, report)
            except Exception as error:
                try:
                    error.from_card_lanes = True        # not the sound, the join or the checks: see card_fault
                except AttributeError:
                    pass
                raise
            note_export('static_cuda', stats)
            if trace:
                trace('static_cuda', stats)
            return [check_segment(i) for i in range(len(parts))]

        cached_cuts = native.get('cut_blends')
        def encode_cached_cuts():
            from .cut_caption import encode as encode_nv12
            def report(payload):
                with lock:
                    total = int(payload['frame'])
                    for i, (first, last) in enumerate(parts):
                        counts[i] = max(counts[i], min(last-first, total-first))
            from .cuda_driver import CudaUnavailable
            from .native_frame_windows import NativeRouteUnavailable
            try:
                stats = encode_nv12(job, parts, files, stop_requested, report)
            except (CudaUnavailable, ImportError) as error:
                if stop_requested() or session_exhausted(error):
                    raise
                raise NativeRouteUnavailable(str(error)) from error
            job.completion_metadata['cut_cuda'] = stats
            if native.get('live_admission'):
                job.completion_metadata.setdefault('nvenc_admission', []).append(dict(
                    count=stats['peak_sessions'], status='live', requested=workers))
            if trace:
                trace('cut_cuda', stats)
            return [check_segment(i) for i in range(len(parts))]

        def encode_shared_device():
            # One FFmpeg scheduler drives independent NVDEC/NVENC sessions on
            # the same primary context. Each MP4 is still a separate re-encode.
            cmds=[build_segment_command(make_part(i)) for i in range(len(parts))]
            argv=cmds[0][:cmds[0].index('-filter_threads')]
            argv+=['-filter_threads',cmds[0][cmds[0].index('-filter_threads')+1],'-init_hw_device','cuda=sourcegpu:0,primary_ctx=1',
                   '-progress','pipe:1','-nostats']
            outputs=[]
            for i,cmd in enumerate(cmds):
                begin=cmd.index('-hwaccel_device')
                source_end=cmd.index('-i',begin)+2
                argv.extend(cmd[begin:source_end])
                out=cmd[source_end:]
                out[out.index('-map')+1]=f'{i}:v:0'
                if encoder=='h264_nvenc' and job.settings.preset=='fast' and job.settings.b_frames<=0:
                    at=out.index('-c:v')+2
                    out[at:at]=['-surfaces','4']
                progress_at=out.index('-progress')
                del out[progress_at:progress_at+3]
                outputs.extend(out)
            command=argv+outputs
            if trace:trace('parallel_video_command',dict(segments=len(parts),command=command))
            def line(value):
                key,_,raw=value.partition('=')
                if key=='frame':
                    with lock:counts[0]=min(parts[0][1]-parts[0][0],int(raw or 0))
            code,logs=_run_streaming_process(command,on_line=line,cancelled=stop_requested,purpose='ffmpeg studio render')
            if code:raise ffmpeg_failure(code,logs,encoder=encoder,fps=float(rate))
            return [check_segment(i) for i in range(len(parts))]

        encoding_started = time.monotonic()
        with ExitStack() as pools:
            submitted = []

            def stop_after_error(future):
                # Don't let a long recording start another GOP while the
                # monitor is waiting for the next tick after a failure.
                if future.cancelled() or future.exception() is not None:
                    stopped.set()

            def submit(pool, task, *args):
                future = pool.submit(copy_context().run, task, *args)
                if delta:
                    future.add_done_callback(stop_after_error)
                submitted.append(future)
                return future

            def check_drain_after_join(exc_type, error, traceback):
                # A caption error or cancellation may unwind the monitor before
                # the encoder reports its timeout. Run last, after both pools.
                from .cuda_drain import DrainTimeout
                if not isinstance(error, DrainTimeout):
                    for future in submitted:
                        if future.done() and not future.cancelled():
                            failure = future.exception()
                            if isinstance(failure, DrainTimeout):
                                raise failure
                return False

            pools.push(check_drain_after_join)
            executor = pools.enter_context(ThreadPoolExecutor(
                max_workers=workers if owned_workers or batched or native.get('shader_gpu') else len(parts)+1, thread_name_prefix='parallel-export'))
            audio_worker = pools.enter_context(ThreadPoolExecutor(
                max_workers=1, thread_name_prefix='parallel-export-audio')) if owned_workers else executor
            audio_future = submit(audio_worker, encode_audio)
            if static:
                futures = [submit(executor, encode_static)]
            elif cached_cuts:
                futures = [submit(executor, encode_cached_cuts)]
            elif shared_shader:
                futures = [submit(executor, encode_shared_shader)]
            elif shared_device:
                futures = [submit(executor, encode_shared_device)]
            elif windows and any(windows[key][0]=='raster' for key in parts):
                # Overlap one painter with the longest NVDEC batches. Keep the first
                # preview available promptly and assemble receipts in timeline order.
                order = sorted(range(len(parts)),key=lambda i:parts[i][1]-parts[i][0],reverse=True)
                raster = next(i for i in order if windows[parts[i]][0]=='raster')
                order.remove(raster)
                order.insert(0,raster)
                if preview:
                    order.remove(0)
                    order.insert(0,0)
                scheduled = {i:submit(executor, encode, i) for i in order}
                futures = [scheduled[i] for i in range(len(parts))]
            else:
                futures = [submit(executor, encode, i) for i in range(len(parts))]
            all_futures = [*futures, audio_future]
            last_report = 0.
            first_positive = False
            captions = ((static or {}).get('sparse') or {}).get('stream')
            try:
                with export_phase('parallel_video_encode', segments=workers,
                                  overlaps='video-only segments and separate continuous audio'):
                    while not all(f.done() for f in futures):
                        if cancelled and cancelled():stopped.set()
                        if captions is not None and captions.future.done():
                            # Unsampled rows also have to pass. A failed
                            # producer stops siblings even before its next cue.
                            captions.finish()
                            captions = None
                        for future in all_futures:
                            if future.done() and future.exception() is not None:
                                stopped.set()
                        if shutil.disk_usage(folder).free < 512*1024**2:
                            raise OSError('临时磁盘空间不足，已停止导出并保留原成片')
                        with lock:done = sum(counts)
                        elapsed = max(.001, time.monotonic()-encoding_started)
                        if progress and (time.monotonic()-last_report >= .5 or (done and not first_positive)):
                            last_report = time.monotonic()
                            first_positive |= done > 0
                            progress(export_progress('encode', message='核验缓存并编码变更片段…' if delta else '并行合成与编码…',
                                video_lanes=min(workers, len(parts)), video_encoder=encoder,
                                out_time_us=round(done/float(rate)*1e6), frame=str(done),
                                fps=f'{done/elapsed:.2f}', speed=f'{done/float(rate)/elapsed:.3f}x',
                                duration_seconds=job.duration_seconds, indeterminate=False,
                                **(delta.journal.progress() if delta else {'encoder':encoder})))
                        wait([f for f in all_futures if not f.done()],timeout=.1,return_when=FIRST_COMPLETED)
                    errors = [f.exception() for f in all_futures if f.done() and f.exception() is not None]
                    _check_cancelled(cancelled)
                    if errors:
                        from .export_resources import let_go
                        let_go(*errors)
                        # A peer stopped because another encoder failed. Keep the
                        # original failure instead of reporting that peer as a user cancellation.
                        raise next((e for e in errors if not isinstance(e, InterruptedError)), errors[0])
                    metadata = futures[0].result() if static or shared_device or shared_shader or cached_cuts else [f.result() for f in futures]
                with export_phase('parallel_audio_wait', wait_only=True, overlaps='audio started before video'):
                    while not audio_future.done():
                        _check_cancelled(cancelled)
                        if shutil.disk_usage(folder).free < 512*1024**2:
                            raise OSError('临时磁盘空间不足，已停止连续音频处理并保留原成片')
                        if finishing and time.monotonic()-last_report >= .5:
                            last_report = time.monotonic()
                            finishing(export_progress('mux', stage_label='混合音轨', message='画面已完成，正在完成连续音轨…',
                                percent=49*min(1., audio_seconds[0]/float(job.duration_seconds))))
                        time.sleep(.1)
                    audio_future.result()
            finally:
                stopped.set()
        encode_elapsed = max(.001, time.monotonic()-encoding_started)
        if progress:
            progress(export_progress('encode', message='增量视频段已就绪' if delta else '并行视频编码完成',
                out_time_us=round(job.duration_seconds*1e6), frame=str(sum(b-a for a,b in parts)),
                fps=f'{sum(b-a for a,b in parts)/encode_elapsed:.2f}',
                speed=f'{job.duration_seconds/encode_elapsed:.3f}x',
                duration_seconds=job.duration_seconds, indeterminate=False,
                **(delta.journal.progress() if delta else {'encoder':encoder})))
        if (native.get('cut_parallel') or transition_cuda) and not all(m.get('parameters') for m in metadata):
            raise NativeSegmentMismatch('无法验证编码分段的解码参数')
        if native.get('cut_parallel') and native.get('caption_layers') and any(
                m.get('sample_aspect_ratio') not in ('1', '1:1', '1/1') for m in metadata):
            raise NativeSegmentMismatch('裁去编码填充后不是方形像素，已停止拼接')
        if smart and not all(m.get('parameters') for m in metadata):
            raise RuntimeError('无法验证智能复制的编码参数')
        if any(m != metadata[0] for m in metadata[1:]):
            differences = {key: [m[key] for m in metadata] for key in metadata[0]
                           if any(m[key]!=metadata[0][key] for m in metadata[1:])}
            note_export('segment_format_difference', differences)
            if delta or job.export_context.get('native_windows'):
                raise NativeSegmentMismatch(f'编码分段规格不一致 {differences}')
            if split:
                raise SplitSegmentMismatch()
            raise RuntimeError('并行导出分段的编码规格不一致，已停止发布')
        _check_cancelled(cancelled)
        if delta:
            delta.journal.verify_working()
        playlist = folder/'video.ffconcat'
        playlist.write_text('ffconcat version 1.0\n'+''.join(
            f"file '{p.name}'\nduration {float(Fraction(last-first)/rate):.9f}\n"
            for p,(first,last) in zip(files,parts)), encoding='utf8')
        partial = folder/('output.partial'+output.suffix)
        command = [str(ffmpeg),'-hide_banner','-loglevel','level+info','-xerror','-y',
                   '-f','concat','-safe','0','-i',str(playlist)]
        if smart or native.get('cut_parallel'):
            at = command.index('-safe')
            command[at:at] = ['-auto_convert', '0']
        # Every audio sample has already been processed once on its continuous
        # timeline. The last process only remuxes compressed packets.
        if audio: command += ['-i', str(audio['path'])]
        if native.get('cut_parallel'):
            command += ['-map','0:v:0'] + (['-map','1:a'] if audio else ['-an']) + ['-c','copy']
        else:
            command += ['-map','0:v:0','-c:v','copy']
            if audio:
                command += ['-map','1:a','-c:a','copy']
            else:command += ['-an']
        command += ['-t',f'{job.duration_seconds:.9f}']
        reserve = 0
        if job.settings.container in {'mp4','mov'}:
            # Graph audio is one mixed output. Legacy multi-audio input maps
            # retain faststart rather than guessing their sample-table budget.
            if job.direct_video_graph or not audio:
                reserve = reserved_moov_bytes(job.duration_seconds, float(rate),
                    job.settings.audio_sample_rate or 48000, int(bool(audio)))
            if transition_cuda and (clock := _movie_clock(rate)):
                command += ['-movie_timescale', str(clock)]
            command += ['-moov_size',str(reserve)] if reserve else ['-movflags','+faststart']
        command += ['-progress','pipe:1','-nostats',str(partial)]
        if finishing:finishing(export_progress('mux', stage_label='封装文件', message='复制视频与连续音频流并封装…', percent=50))
        job.export_context['active_stage'] = 'mux'
        # Recheck with actual sizes: CQ estimates cannot predict every source,
        # and other applications can consume disk space during the encode.
        segment_sizes = [p.stat().st_size for p in files]
        segment_bytes = sum(segment_sizes)
        audio_bytes = audio['path'].stat().st_size if audio else 0
        available = shutil.disk_usage(folder).free
        needed = segment_bytes + audio_bytes + reserve + 512*1024**2
        note_export('parallel_mux_space', dict(free_bytes=available, required_bytes=needed,
            segment_bytes=segment_bytes, audio_bytes=audio_bytes))
        if available < needed:
            raise OSError('临时磁盘剩余空间不足以封装成片；原成片已保留，请释放空间后重试')
        released = set()
        joined_at = 0.
        def joined(frames):
            nonlocal joined_at
            if finishing and time.monotonic()-joined_at >= .2:
                joined_at = time.monotonic()
                finishing(export_progress('mux', stage_label='封装文件', message='复制视频与连续音频流并封装…',
                                          percent=50+49*min(1.,frames/max(1,parts[-1][1]))))
        def mux_progress(line):
            key, separator, raw = line.partition('=')
            if not separator or key != 'frame':return
            try:frames = int(raw.strip())
            except ValueError:return
            joined(frames)
            if delta:
                return  # Keep every segment until the validated index is committed.
            # The concat demuxer has moved beyond this file only after a video
            # packet from its successor was muxed. Audio/out_time can run ahead
            # and cannot prove consumption. Never delete the currently read file.
            for i, (_, last) in enumerate(parts[:-1]):
                if not static and not cached_cuts and i not in released and frames > last:
                    if release_private_media(files[i], 'consumed_video_segment',
                            'mux video packet count passed segment end; next segment is being read'):
                        released.add(i)
        with export_phase('parallel_join_and_audio', video='stream copy', audio='prepared continuous stream copy',
                          segment_bytes=sum(p.stat().st_size for p in files), moov_reserved_bytes=reserve):
            copied = False
            if packet_join:
                try:
                    # For a short video-only file the sample count is known.
                    # Reserve a small front table instead of moving mdat on close.
                    frames = parts[-1][1]
                    native_reserve = reserve or (4096*((4096+32*frames+4095)//4096) if frames>=900 else 0)
                    _join_video_packets(files,parts,rate,partial,native_reserve,cancelled,opened_segments,audio,
                                        joined if progress else None)
                    copied = True
                    note_export('native_packet_mux',dict(segments=len(files)))
                except InterruptedError:
                    raise
                except (ImportError,OSError,ValueError,AttributeError) as exc:
                    note_export('native_packet_mux_fallback',dict(reason=str(exc)))
                    partial.unlink(missing_ok=True)
            code,logs = 0,''
            if not copied:
                close_segments()
                if trace:trace('parallel_final_mux_command', command)
                code, logs = _run_streaming_process(command, on_line=mux_progress,
                    cancelled=cancelled, purpose='parallel export final mux')
            if code and reserve and any(s in str(logs).lower() for s in (
                    'reserved_moov_size is too small', 'not enough room for moov atom')):
                _check_cancelled(cancelled)
                note_export('mux_retry', dict(reason='reserved moov space insufficient', layout='faststart'))
                partial.unlink(missing_ok=True)
                if released:
                    # Early release lowers the ordinary peak from two whole
                    # films toward 1.5. A rare undersized-header retry rebuilds
                    # only consumed private segments from the same immutable
                    # job, rather than retaining a whole-film backup normally.
                    needed = sum(segment_sizes[i] for i in released)+512*1024**2
                    if shutil.disk_usage(folder).free < needed:
                        raise OSError('封装回退所需空间不足，原成片已保留')
                    if source_identity() != snapshot:
                        raise SourceChanged('封装回退前源素材已改变，已停止发布并保留原成片')
                    stopped.clear()  # Original workers have all joined.
                    with export_phase('parallel_mux_recovery', segments=sorted(released)):
                        for i in sorted(released):
                            _check_cancelled(cancelled)
                            if encode(i, recovery=True) != metadata[i]:
                                raise RuntimeError('封装回退重建分段规格不一致，已停止发布')
                    job.completion_metadata['parallel_mux_rebuilt_segments'] = sorted(released)
                at = command.index('-moov_size')
                command[at:at+2] = ['-movflags','+faststart']
                code, logs = _run_streaming_process(command, cancelled=cancelled, purpose='parallel export final mux retry')
        if code:raise ffmpeg_failure(code, logs, encoder=job.settings.encoder, fps=float(rate))
        # The final staged file is complete and independently checkable. Keep
        # segments until mux/retry succeeds, then release them before QA/poster
        # decoding. A failed check still cannot touch the previous publication.
        for path in files + ([audio['path']] if audio else []):
            if delta or not path.exists():continue
            release_private_media(path, 'encoded_segment' if path in files else 'continuous_audio',
                'final mux closed successfully; validation reads staged output')
        job.completion_metadata['parallel_mux_early_released_bytes'] = sum(segment_sizes[i] for i in released)
        if progress:progress(export_progress('validate', message='检查成片…'))
        options = output_validation_options(job)
        if windows:
            options['reuse_decoders'] = True
        options['cut_points'] += [first/float(rate) for first, _ in parts[1:]]
        metadata = validate_output(ffmpeg, partial, duration=job.duration_seconds, fps=float(rate),
            cancelled=cancelled, preview_path=job.completion_preview_path, **options)
        metadata['picture_fallback_frames'] = sum(fallback_counts)
        metadata['puppet_fallback_frames'] = sum(puppet_counts)
        metadata['parallel_temporary_media_bytes'] = segment_bytes+audio_bytes+partial.stat().st_size
        metadata['parallel_temporary_media_scope'] = 'mux-stage upper bound; actual sampled peak is in resource timeline'
        metadata['parallel_audio_source_bytes'] = source_bytes
        metadata['parallel_segments'] = workers
        metadata['actual_encoder'] = encoder
        metadata['continuous_audio_mode'] = audio['mode'] if audio else 'AUDIO_NONE'
        if source_identity() != snapshot:
            raise SourceChanged('导出期间源媒体已改变，已停止发布')
        if delta or static_graph or smart or transition_cuda or windows or native.get('shader_gpu'):
            from .mp4_frame_clock import regular_video_samples
            from .native_frame_windows import NativeRouteUnavailable
            if not regular_video_samples(partial, partial.stat().st_size, rate, parts[-1][1]):
                if delta:
                    raise NativeSegmentMismatch('增量片段与成片帧时钟不一致')
                raise NativeRouteUnavailable('joined video sample times differ from the output grid')
        if delta:
            delta.journal.verify_working()
            metadata['delta'] = delta.finish(files, audio)
            if trace:
                trace('delta_result', metadata['delta'])
        from .smart_gop import remember_output
        remember_output(partial, ffmpeg, job, cancelled)
        publish_output(partial, output, job, metadata, cancelled=cancelled)
        if delta:
            delta.journal.published()
        note_export('parallel_video_finished', dict(segments=workers, encoded_frames=sum(b-a for a,b in (metadata['delta']['encoded'] if delta else parts))))
        notify_after_publication(job, progress, export_progress('mux', message='导出完成', percent=100))
    return output
