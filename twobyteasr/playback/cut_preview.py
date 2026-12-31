"""Prepare an immutable project-time preview for a supported primary cut lane.

The worker reuses already encoded, exact source intervals across revisions.
Only the packet-copy step assembles the new project order. The edited media
and export graph stay bound to original asset IDs and source coordinates.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
from hashlib import sha256
import json
from math import ceil, floor
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

from ..system.processes import popen_hidden_subprocess, run_hidden_subprocess

CACHE_BYTES = 1536 * 1024 * 1024
CODEC_VERSION = 3
PCM_BYTES_PER_MS = 48 * 2 * 4


@dataclass(frozen=True)
class CutRun:
    path: str
    start_ms: int
    end_ms: int
    audio_stream: int | None
    gain_db: float


@dataclass(frozen=True)
class PrimaryCutPreview:
    track_id: str
    runs: tuple[CutRun, ...]
    duration_ms: int

    @property
    def audible(self):
        return any(run.audio_stream is not None for run in self.runs)


def single_source_cut_stops(spec):
    """Decoder out-points for continuous source intervals on a supported V1 cut."""
    if spec is None or not spec.runs:
        return None
    path = spec.runs[0].path
    project_end = 0
    source_stops = []
    project_stops = []
    for run in spec.runs:
        if run.path != path:
            return None
        project_end += run.end_ms - run.start_ms
        if source_stops and run.start_ms == source_stops[-1]:
            source_stops[-1] = run.end_ms
            project_stops[-1] = project_end
        else:
            source_stops.append(run.end_ms)
            project_stops.append(project_end)
    return (path, tuple(project_stops), tuple(source_stops)) if len(source_stops)>1 else None


def eligible_automatic_cut_preview(project, plan, spec):
    """Bound the speculative render and leave authored processing on the canonical route."""
    if (spec is None or spec.duration_ms > 30_000 or len(spec.runs) > 12
            or single_source_cut_stops(spec) is None
            or any(run.gain_db or run.end_ms > 60_000 for run in spec.runs)
            or any(left.end_ms >= right.start_ms for left, right in zip(spec.runs, spec.runs[1:]))):
        return False
    path = Path(spec.runs[0].path)
    if path.suffix.lower() not in {'.mp4', '.mkv', '.mov'}:
        return False
    clips = [clip for track, index, _ in plan.tracks if track.id == spec.track_id
             for _, clip, _ in index.rows]
    if not clips or any(clip.effects.keys() - {'blendMode', 'chromaKey'} for clip in clips):
        return False
    metadata = plan.assets[clips[0].asset_id].video_metadata
    try:
        width = int(metadata.get('width') or project.media.width or 0)
        height = int(metadata.get('height') or project.media.height or 0)
        fps = float(Fraction(str(metadata.get('fps') or 0)))
    except (TypeError, ValueError, ZeroDivisionError, OverflowError):
        return False
    return 0 < width <= 1920 and 0 < height <= 1080 and 0 <= fps <= 60


def describe_primary_cut_preview(project, plan) -> PrimaryCutPreview | None:
    """Use the canonical path for graphs the prepared renderer cannot match."""
    if getattr(plan,'linked_preview',None) is not None:
        return plan.linked_preview.preview
    from ..projects.studio_project import VideoTransform
    from ..timeline.studio_media_pool import asset_has_video
    from ..timeline.studio_transitions import transition_records

    active = [(track, index) for track, index, _ in plan.tracks if index.rows]
    if len(active) != 1 or active[0][0].id != plan.primary_track_id:
        return None
    if (plan.windows or transition_records(project, 'audio')
            or project.studio_state.get('av_sync_overrides') or plan.duration_ms != plan.graph_duration_ms):
        return None
    track, index = active[0]
    audio = {}
    for layer in plan.audio_graph['segments']:
        audio.setdefault(layer['clip_id'], []).append(layer)
    runs = []
    previous_end = 0
    default = VideoTransform()
    sources={}
    for _, clip, _ in index.rows:
        asset = plan.assets[clip.asset_id]
        if clip.asset_id not in sources:
            source=Path(asset.canonical_source)
            if not source.is_absolute() or source.suffix.lower() not in {'.mp4', '.mkv', '.mov', '.flv'} or not asset_has_video(asset):
                return None
            sources[clip.asset_id]=source
        source=sources[clip.asset_id]
        if not (clip.playback_rate == 1 and clip.transform == default
                and (clip.effects.get('blendMode') or 'normal') == 'normal'
                and not (clip.effects.get('chromaKey') or {}).get('enabled')):
            return None
        length = clip.timeline_out_ms - clip.timeline_in_ms
        if (length <= 0 or clip.timeline_in_ms != previous_end
                or clip.source_out_ms - clip.source_in_ms != length
                or clip.source_out_ms > asset.duration_ms):
            return None
        previous_end = clip.timeline_out_ms
        layers = audio.pop(clip.id, ())
        if len(layers) > 1:
            return None
        layer = layers[0] if layers else None
        if layer is not None and (
                layer['timeline_in_ms'] != clip.timeline_in_ms or layer['timeline_out_ms'] != clip.timeline_out_ms
                or layer['source_in_ms'] != clip.source_in_ms or layer['source_out_ms'] != clip.source_out_ms
                or (layer['source_path'] != asset.canonical_source and Path(layer['source_path']) != source)
                or layer['playback_rate'] != 1 or layer['stream_start_ms']
                or layer.get('effects') or layer['audio_envelopes']):
            return None
        part = CutRun(str(source), clip.source_in_ms, clip.source_out_ms,
            layer['stream_index'] if layer is not None else None,
            layer['gain_db'] + layer['project_gain_db'] if layer is not None else 0.)
        if runs and (runs[-1].path, runs[-1].end_ms, runs[-1].audio_stream, runs[-1].gain_db) == (
                part.path, part.start_ms, part.audio_stream, part.gain_db):
            runs[-1] = replace(runs[-1], end_ms=part.end_ms)
        else:
            runs.append(part)
    if audio or len(runs) < 2 or previous_end != plan.duration_ms:
        return None
    # Entirely source-contiguous video keeps its existing zero-seek path,
    # including when an audio-only change splits it into separate runs.
    if all(a.path == b.path and a.end_ms == b.start_ms for a, b in zip(runs, runs[1:])):
        return None
    return PrimaryCutPreview(track.id, tuple(runs), previous_end)


@dataclass(frozen=True)
class VideoFormat:
    width: int
    height: int
    rate: Fraction
    aspect: str
    color: tuple[tuple[str, str], ...]


def _probe(path, ffprobe, cancelled):
    if cancelled.is_set():
        raise InterruptedError('preview superseded')
    result = run_hidden_subprocess(
        [str(ffprobe), '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path],
        purpose='inspect cut preview input', capture_output=True, check=True, timeout=12)
    data = json.loads(result.stdout)
    video = next(s for s in data['streams'] if s['codec_type'] == 'video')
    if (video.get('pix_fmt') not in {'yuv420p', 'yuvj420p'}
            or video.get('field_order') not in (None, 'unknown', 'progressive')
            or any(s.get('rotation') for s in video.get('side_data_list', ()))
            or abs(float(data['format'].get('start_time', 0))) > (.25 if Path(path).suffix.lower()=='.flv' else .001)):
        raise ValueError('source display or timestamp format requires the original preview')
    rate = Fraction(video['avg_frame_rate'])
    if not (rate > 0 and rate == Fraction(video['r_frame_rate'])):
        raise ValueError('cut preview requires a fixed, verified frame cadence')
    if Path(path).suffix.lower() == '.flv':
        from .avsync import scan_timestamp_gaps

        scan = scan_timestamp_gaps(path, ffprobe, cancelled=cancelled.is_set)
        if scan.status != 'healthy' or not scan.map.is_identity or scan.scanned_packets <= 0:
            raise ValueError('recording timestamp gaps require the original preview')
    color_flags = {'color_range':'color_range', 'color_space':'colorspace',
                   'color_transfer':'color_trc', 'color_primaries':'color_primaries'}
    color = tuple((flag, str(video[name])) for name, flag in color_flags.items()
                  if video.get(name) not in (None, 'unknown', 'unspecified'))
    return VideoFormat(video['width'], video['height'], rate, video.get('sample_aspect_ratio', '1:1'), color)


def _encode(command, path, cancelled, limit_s):
    with popen_hidden_subprocess(command, purpose='prepare a cut preview segment',
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, own_process_tree=True) as process:
        deadline = monotonic() + limit_s
        while process.poll() is None:
            if cancelled.wait(.05) or monotonic() >= deadline:
                process.kill()
                process.wait(timeout=5)
                raise InterruptedError('preview superseded') if cancelled.is_set() else TimeoutError('preview conversion timed out')
            if path.exists() and path.stat().st_size > CACHE_BYTES:
                process.kill()
                process.wait(timeout=5)
                raise OSError('preview cache budget exceeded')
        if process.returncode or not path.is_file() or path.stat().st_size == 0:
            raise OSError(f'preview transcoder did not produce media ({process.returncode})')


def _run_key(run, stat, frame_format, audible):
    return sha256(repr((CODEC_VERSION, run, stat.st_size, stat.st_mtime_ns, frame_format, audible)).encode()).hexdigest()


def _input_stamp(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns


def _write_source_pcm(ffmpeg, path, stream, ranges, cancelled):
    """Decode each needed audio stream once and slice on its sample clock.

    A container's millisecond packet PTS is too coarse to locate the first
    PCM sample at a seam. Decoding from the content origin preserves sample
    identity even when video seeks through separate GOPs in parallel.
    """
    starts = sorted(ranges)
    position = 0
    next_range = 0
    active = []
    stop_watch = Event()
    with popen_hidden_subprocess([str(ffmpeg), '-nostdin', '-v', 'error', '-i', path,
            '-map', f'0:a:{stream}', '-vn', '-ac', '2', '-ar', '48000',
            '-f', 'f32le', 'pipe:1'], purpose='decode cut preview sample clock',
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, own_process_tree=True) as process:
        deadline = monotonic() + max(30., starts[-1][1] / PCM_BYTES_PER_MS / 1500)

        def watch():
            while not stop_watch.wait(.1):
                if cancelled.is_set() or monotonic() >= deadline:
                    process.kill()
                    return

        watcher = Thread(target=watch, name='cut-preview-pcm-cancellation', daemon=True)
        watcher.start()
        try:
            while next_range < len(starts) or active:
                data = process.stdout.read(256*1024)
                if not data:
                    raise OSError('audio decode did not reach all retained samples')
                end = position + len(data)
                while next_range < len(starts) and starts[next_range][0] < end:
                    active.append(starts[next_range])
                    next_range += 1
                remaining = []
                for start, stop, destination in active:
                    with destination.open('ab') as pcm:
                        pcm.write(data[max(0, start-position):min(len(data), stop-position)])
                    if stop > end:
                        remaining.append((start, stop, destination))
                active = remaining
                position = end
            if cancelled.is_set():
                raise InterruptedError('preview superseded')
        finally:
            stop_watch.set()
            watcher.join(timeout=1)
            # Last retained sample can be well before the container EOF.
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)


def _prepare_pcm(fragments, ffmpeg, scratch, cancelled, verify_budget):
    from collections import defaultdict
    by_source = defaultdict(list)
    targets = {}
    pcm_bytes = 0
    for target, run, *_ in fragments:
        if target.is_file() or target in targets or run.audio_stream is None:
            continue
        destination = targets[target] = scratch / (target.stem+'.pcm')
        start = run.start_ms * PCM_BYTES_PER_MS
        end = run.end_ms * PCM_BYTES_PER_MS
        by_source[run.path, run.audio_stream].append((start, end, destination))
        pcm_bytes += end-start
    verify_budget(pcm_bytes)
    for (path, stream), ranges in by_source.items():
        _write_source_pcm(ffmpeg, path, stream, ranges, cancelled)
    return targets, pcm_bytes


def prepare_primary_cut_preview(spec, ffmpeg, root, cancelled, *, retain=(), automatic=False):
    """Build verified fragments and publish the complete preview with replace()."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    ffmpeg = Path(ffmpeg)
    ffprobe = ffmpeg.with_name('ffprobe'+ffmpeg.suffix)
    formats = {}
    stamps = {}
    fragments = []
    protected = {Path(name).name for name in retain}
    for run in spec.runs:
        if run.path not in formats:
            stat = Path(run.path).stat()
            stamps[run.path] = (stat.st_size, stat.st_mtime_ns)
            fmt = _probe(run.path, ffprobe, cancelled)
            if automatic and (fmt.width > 1920 or fmt.height > 1080 or fmt.rate > 60):
                raise ValueError('source exceeds automatic cut preview format limits')
            formats[run.path] = (fmt, stat)
        fmt, stat = formats[run.path]
        if fmt != next(iter(formats.values()))[0]:
            raise ValueError('cut preview sources differ in geometry or frame format')
        frame_start = run.start_ms * fmt.rate / 1000
        frame_end = run.end_ms * fmt.rate / 1000
        grid_aligned = (Path(run.path).suffix.lower() != '.flv' and
                        all(abs(point - round(point)) <= fmt.rate / 2000 for point in (frame_start, frame_end)))
        target = root / (_run_key(run, stat, fmt, spec.audible)+'.mov')
        expected_count = round(frame_end)-round(frame_start)
        count_range = ((expected_count, expected_count) if grid_aligned else
            (max(1, floor(frame_end-frame_start)), max(1, ceil(frame_end-frame_start))))
        fragments.append((target, run, fmt, count_range, grid_aligned))
        protected.add(target.name)
    montage = root / ('timeline-'+sha256(''.join(file.name for file, *_ in fragments).encode()).hexdigest()+'.mov')
    if cancelled.is_set():
        raise InterruptedError('preview superseded')
    if montage.is_file():
        montage.touch()
        return montage
    # Only worker-owned preview results live here. Evict old revisions before
    # any new reads or writes, preserving the currently bound playback file.
    protected.add(montage.name)
    existing = sorted(root.glob('*.mov'), key=lambda name: name.stat().st_mtime_ns)
    used = sum(name.stat().st_size for name in existing)
    reclaim_to = CACHE_BYTES * .55
    for old in existing:
        if used <= reclaim_to:
            break
        if old.name not in protected:
            size = old.stat().st_size
            old.unlink(missing_ok=True)
            used -= size

    def verify_budget(extra):
        if used+extra > CACHE_BYTES:
            raise OSError('preview cache budget exceeded')

    with TemporaryDirectory(prefix='pcm-', dir=root) as scratch:
        pcm_files, pcm_bytes = _prepare_pcm(fragments, ffmpeg, Path(scratch), cancelled, verify_budget)
        used += pcm_bytes
        for added_bytes in _encode_fragments(spec, ffmpeg, ffprobe, cancelled, stamps, fragments, pcm_files, verify_budget):
            used += added_bytes
        used -= pcm_bytes
    return _assemble_preview(spec, ffmpeg, ffprobe, cancelled, stamps, fragments, montage, verify_budget)


def _encode_fragments(spec, ffmpeg, ffprobe, cancelled, stamps, fragments, pcm_files, verify_budget):
    from ..timeline.studio_track_gain import gain_amplitude

    for target, run, fmt, count_range, grid_aligned in fragments:
        if cancelled.is_set():
            raise InterruptedError('preview superseded')
        if target.is_file():
            continue
        length_ms = run.end_ms - run.start_ms
        duration = length_ms / 1000
        command = [str(ffmpeg), '-nostdin', '-v', 'error', '-y', '-threads', '3', '-an',
                   '-ss', f'{run.start_ms/1000:.6f}', '-i', run.path]
        if target in pcm_files:
            command += ['-f', 'f32le', '-ar', '48000', '-ac', '2', '-i', str(pcm_files[target])]
        elif spec.audible:
            command += ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']
        if grid_aligned:
            timing = f'fps={fmt.rate}:start_time=0,trim=end_frame={count_range[0]}'
        else:
            # Seek drops earlier source pictures. Promote the first decoded
            # picture to the actual cut time, then preserve the later PTS.
            timing = f"trim=end={duration:.6f},settb=1/1000000,setpts='if(eq(N,0),0,PTS)'"
        command += ['-map', '0:v:0', '-vf', timing, '-fps_mode', 'passthrough',
                    '-enc_time_base:v', '1:1000000',
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '18',
                    '-threads', '3', '-pix_fmt', 'yuv420p', '-g', '30', '-bf', '0',
                    '-video_track_timescale', '1000000']
        for name, value in fmt.color:
            command += ['-'+name, value]
        if spec.audible:
            gain = gain_amplitude(run.gain_db)
            command += ['-map', '1:a:0', '-af', f'volume={gain:.12f},'
                f'atrim=end_sample={48*length_ms},asetpts=N/SR/TB',
                '-c:a', 'pcm_f32le', '-ar', '48000', '-ac', '2']
        else:
            command += ['-an']
        staging = target.with_suffix('.partial')
        try:
            _encode(command+['-t', f'{duration:.6f}', '-f', 'mov', str(staging)], staging, cancelled,
                    max(30, duration*2))
            _verify_fragment(staging, ffprobe, count_range, length_ms, spec.audible)
            size = staging.stat().st_size
            verify_budget(size)
            if _input_stamp(run.path) != stamps[run.path]:
                raise OSError('preview source changed during preparation')
            staging.replace(target)
            yield size
        finally:
            staging.unlink(missing_ok=True)


def _assemble_preview(spec, ffmpeg, ffprobe, cancelled, stamps, fragments, montage, verify_budget):
    if any(_input_stamp(path) != stamp for path, stamp in stamps.items()):
        raise OSError('preview source changed during preparation')
    staging = montage.with_suffix('.partial')
    script = montage.parent / (uuid4().hex+'.ffconcat')
    try:
        script.write_text('ffconcat version 1.0\n'+''.join(
            f"file '{file.name}'\nduration {(run.end_ms-run.start_ms)/1000:.6f}\n" for file, run, *_ in fragments),
            encoding='ascii', newline='\n')
        verify_budget(sum(file.stat().st_size for file, *_ in fragments))
        _encode([str(ffmpeg), '-nostdin', '-v', 'error', '-y', '-f', 'concat', '-safe', '1',
                 '-i', str(script), '-c', 'copy', '-f', 'mov', str(staging)],
                staging, cancelled, max(30, spec.duration_ms/1000))
        _verify_fragment(staging, ffprobe, tuple(sum(count_range[i] for _, _, _, count_range, _ in fragments)
                                                for i in (0, 1)),
                         spec.duration_ms, spec.audible)
        if cancelled.is_set():
            raise InterruptedError('preview superseded')
        staging.replace(montage)
    finally:
        script.unlink(missing_ok=True)
        staging.unlink(missing_ok=True)
    return montage


def _verify_fragment(path, ffprobe, frame_counts, length_ms, audible):
    result = run_hidden_subprocess([str(ffprobe), '-v', 'error', '-show_streams', '-of', 'json', str(path)],
        purpose='verify prepared preview frame and sample counts', capture_output=True, check=True, timeout=12)
    streams = json.loads(result.stdout)['streams']
    video = next(s for s in streams if s['codec_type'] == 'video')
    audio = next((s for s in streams if s['codec_type'] == 'audio'), None)
    if not frame_counts[0] <= int(video['nb_frames']) <= frame_counts[1] or bool(audio) != audible:
        raise ValueError('preview segment frame count or audio stream is incomplete')
    if audio and (Fraction(audio['time_base']) * int(audio['duration_ts']) != Fraction(length_ms,1000)
                  or int(audio['sample_rate']) != 48000):
        raise ValueError('preview segment sample count does not cover its project interval')
