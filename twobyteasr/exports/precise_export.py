"""Packet export of frozen Studio timelines. Never snap an edit."""
from dataclasses import dataclass
from time import perf_counter
from pathlib import Path
from fractions import Fraction
import json
import os

from .export_run_log import note_export
from .export_performance import export_phase
from .export_scratch import temporary_artifact
from .export_validation import output_validation_options, publish_output, validate_output


class FullEncodeRequired(ValueError):
    """The requested output needs new pixels. The encoder has not failed."""


@dataclass(frozen=True)
class Plan:
    parts: tuple
    audio: str
    identities: dict
    whole: bool
    smart_first: bool = False
    requested: tuple = ()
    retimes: dict | None = None
    edge_crf: int | None = None
    fps: float = 0.


def identity(path):
    from ..system.preparation_cache import change_time
    with path.open('rb', buffering=0) as handle:
        st = os.fstat(handle.fileno())
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, change_time(handle)


def _probe(ffmpeg, path, cancelled):
    import subprocess
    import time
    from ..system.processes import popen_hidden_subprocess, stop_process_tree
    probe = Path(ffmpeg).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    command = [str(probe), '-v', 'error', '-show_streams', '-show_chapters',
               '-show_format', '-show_data_hash', 'sha256', '-of', 'json', str(path)]
    child = popen_hidden_subprocess(command, purpose='Studio packet compatibility',
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    deadline = time.monotonic() + 15
    try:
        while True:
            if cancelled():
                raise InterruptedError()
            if time.monotonic() > deadline:
                raise ValueError('分析素材超时')
            try:
                stdout, stderr = child.communicate(timeout=.1)
                break
            except subprocess.TimeoutExpired:
                continue
    finally:
        if child.poll() is None:
            stop_process_tree(child)
            child.communicate(timeout=3)
    if child.returncode or stderr.strip():
        raise ValueError('无法确认素材完整性')
    with export_phase('probe_json'):
        data = json.loads(stdout)
    for stream in data['streams']:
        tags = stream.pop('tags', {})
        stream['tags'] = {k: tags[k] for k in ('rotate', 'DURATION') if k in tags}
    info = data['format']
    return [data['streams'], {k: v for k,v in info.items() if k not in ('filename','tags')},
            bool(data.get('chapters'))]


def probe_streams(ffmpeg, path, cancelled):
    from .precise_cache import cached
    probe = Path(ffmpeg).with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    def load():
        with export_phase('ffprobe_process'):
            return _probe(ffmpeg, path, cancelled)
    with export_phase('metadata_lookup'):
        return cached(path, f'probe3:{identity(probe)}', load, cancelled)


def inspect_source(ffmpeg, path, cancelled):
    streams, info, chapters = probe_streams(ffmpeg, path, cancelled)
    if (path.suffix.lower() != '.mp4' or chapters or
            not streams or streams[0]['codec_type'] != 'video' or any(s['codec_type'] != 'audio' for s in streams[1:])):
        raise ValueError('剪切要求无章节的单视频 MP4')
    v = streams[0]
    if (v['codec_name'] != 'h264' or v['codec_tag_string'] != 'avc1' or
            not v.get('extradata_hash') or v['pix_fmt'] != 'yuv420p' or
            v.get('sample_aspect_ratio', '1:1') not in ('1:1', 'N/A') or
            v.get('side_data_list') or v.get('tags', {}).get('rotate') or
            v.get('color_transfer') in ('smpte2084', 'arib-std-b67') or
            float(v['start_time']) or float(info['start_time']) or
            Fraction(v['avg_frame_rate']) != Fraction(v['r_frame_rate'])):
        raise ValueError('视频需为零起点、无旋转的恒帧率 SDR AVC 8 位')
    return streams


def picture_parts(job, graph, *, allow_whole=False, placements_ms=None, timing=None):
    from .audio_export import _checked_rate
    from .export_filtergraph import direct_video_layout
    from .effect_stream import has_video_effects
    s = job.settings
    if job.ass_path:
        raise FullEncodeRequired('启用了字幕烧录')
    if (s.audio_codec not in ('copy', 'none', 'aac') or (not allow_whole and (s.codec != 'h264' or s.container != 'mp4' or s.pixel_format != 'yuv420p'))
            or s.profile or s.level or s.gop or s.b_frames != -1
            or s.quality_mode not in ('crf', 'cq') or job.export_context.get('force_video_encode')):
        raise FullEncodeRequired('指定了视频编码或画质转换')
    layout = direct_video_layout(graph)
    if not layout or layout['layers'] or has_video_effects(graph):
        raise FullEncodeRequired('有转场、画面合成或特效')
    sources = {a['asset_id']: Path(a['canonical_source']).resolve() for a in graph['media_pool']}
    cursor = round((job.start_seconds or 0)*1000)
    origin = cursor
    end = cursor + round(job.duration_seconds*1000)
    parts = []
    for c in layout['base']:
        a, b = max(cursor, c['timeline_in_ms']), min(end, c['timeline_out_ms'])
        if b <= a:
            continue
        raw = c.get('playback_rate', 1)
        speed = 1 if raw == 1 else Fraction(str(_checked_rate(raw)))
        # Whole-file, concat and lossless callers must never copy a retime.
        if ((a != cursor and (not parts or placements_ms is None))
                or (speed != 1 and (timing is None or job.export_context.get('delivery_mode') == 'lossless')) or
                any(val for key, val in (c.get('effects') or {}).items() if key not in ('blendMode', 'chromaKey'))):
            raise FullEncodeRequired('剪辑含空隙、变速或画面处理')
        start = c['source_in_ms'] + (a - c['timeline_in_ms']) * speed
        stop = start + (b - a) * speed
        if speed != 1 and 0 < stop - c['source_out_ms'] <= speed / 2:
            # A project endpoint is stored to the nearest millisecond.
            stop = c['source_out_ms']
        if start < 0 or start >= stop or stop > c['source_out_ms']:
            raise ValueError('片段超出源范围')
        if timing is not None:
            timing.append((Fraction(b-a, 1000), speed))
        if placements_ms is not None:
            placements_ms.append(a-origin)
        parts.append((sources[c['asset_id']], start/1000, stop/1000))
        cursor = b
    if cursor != end or not parts:
        raise ValueError('视频未覆盖整个输出范围')
    return tuple(parts)


def same_audio(job, parts, layers):
    if job.settings.audio_codec != 'copy' or len(parts) != len(layers):
        return False
    cursor = round((job.start_seconds or 0)*1000)
    for (path, a, b), row in zip(parts, sorted(layers, key=lambda x: x['timeline_in_ms'])):
        if (Path(row['source_path']).resolve() != path or row['timeline_in_ms'] != cursor
                or row['source_in_ms'] != round(a*1000) or row['gain_db'] or row['playback_rate'] != 1
                or 'playbackPitchV1' in row or row.get('project_gain_db') or row.get('audio_envelopes')
                or row.get('stream_index') or row.get('stream_start_ms')):
            return False
        cursor += round((b-a)*1000)
        if cursor != row['timeline_out_ms']:
            return False
    return True


def intact_audio(job, graph):
    """Serial video encode can still map a whole unchanged MP4 AAC track."""
    if (not job.export_context.get('delivery_mode') or job.settings.container != 'mp4'
            or job.settings.audio_codec != 'copy' or job.settings.audio_sample_rate
            or job.settings.audio_channels or len(graph['audio_mix']) != 1
            or not job.duration_seconds or job.export_context.get('damage_recovery')):
        return None
    import av
    from .packet_merge import _audio_header
    path = Path(graph['audio_mix'][0]['source_path']).resolve()
    if path.suffix.lower() != '.mp4' or not same_audio(job, [(path, 0, job.duration_seconds)], graph['audio_mix']):
        return None
    try:
        with av.open(str(path), timeout=4) as source:
            if source.start_time != 0:
                return None
            _audio_header(source, Fraction(str(job.duration_seconds)), True)
            return str(path)
    except (OSError, ValueError, TypeError):
        return None


def analyze(ffmpeg, job, graph, cancelled):
    placements, timing = [], []
    parts = picture_parts(job, graph, placements_ms=placements, timing=timing)
    layers = graph['audio_mix'] if job.settings.audio_codec != 'none' else []
    paths = {p for p, _, _ in parts} | {Path(x['source_path']).resolve() for x in layers}
    identities = {p: identity(p) for p in paths}
    signature = None
    whole = True
    streams = {}
    configs = set()
    normalized = None
    smart_first = False
    copy_audio = bool(layers and same_audio(job, parts, layers))
    for p, first, last in parts:
        if cancelled():
            raise InterruptedError()
        if p not in streams:
            streams[p] = inspect_source(ffmpeg, p, cancelled)
        v, *audio = streams[p]
        sig = tuple(v.get(k) for k in (
            'profile level width height pix_fmt refs has_b_frames color_range '
            'color_space color_transfer color_primaries chroma_location avg_frame_rate').split())
        if signature and sig != signature:
            raise ValueError('视频编码参数、色彩或帧率不一致')
        signature = sig
        configs.add(v['extradata_hash'])
        if len(configs) > 1:
            import av
            from .avc_timing import transport_free
            for source in (parts[0][0], p):
                with av.open(str(source), timeout=4) as mux:
                    config = transport_free(mux.streams.video[0].codec_context.extradata)
                    if normalized is not None and normalized != config:
                        raise ValueError('视频解码参数集不一致')
                    normalized = config
            smart_first = True
        s = job.settings
        rate = Fraction(v['avg_frame_rate'])
        wanted = s.fps or graph['fps'] or float(rate)
        if ((s.width or graph['width'], s.height or graph['height']) != (v['width'], v['height'])
                or abs(float(rate)-wanted) > 1e-6):
            raise FullEncodeRequired('工程或输出需要缩放、转换帧率')
        if last > float(v['duration']) + .00051:
            raise ValueError('片段超出实际视频范围')
        whole &= first == 0 and abs(last - float(v['duration'])) <= .000501
        if (len(audio) != 1 or audio[0]['codec_name'] != 'aac' or float(audio[0]['start_time'])
                or abs(float(audio[0]['duration'])-float(v['duration'])) > .001
                or s.audio_sample_rate or s.audio_channels):
            copy_audio = False
    from .precise_clock import quantize_edits
    pictures, retimes = quantize_edits(parts, rate, placements_ms=placements, timing=timing, start=Fraction(round((job.start_seconds or 0)*1000), 1000))
    pictures = tuple(pictures)
    if any(speed != 1 for _, speed in timing):
        if retimes and len(retimes) == len(pictures):
            raise FullEncodeRequired('所有画面均需变速处理')
        whole = copy_audio = False
        smart_first = True
    # Even a 1x edit may need boundary frames. Use the same source PPS
    # matching and requested quality for those edges as for a speed edit.
    from .studio_render import RenderSettings
    edge_crf = s.quality if s.encoder == 'libx264' else RenderSettings().quality
    if sum(round((end-start)*1000) for _,start,end in parts) != round(job.duration_seconds*1000):
        whole = False
        copy_audio = False
    if not pictures:
        raise ValueError('无有效画面')
    # The requested edit must stay within the file. Only the very last
    # quantized sample may need the compositor's one-frame EOF hold.
    for i, (p, a, b) in enumerate(pictures):
        if b > float(streams[p][0]['duration']) + .00051:
            if i != len(pictures)-1 or whole:
                raise ValueError('画面需要额外补帧')
            smart_first = True
    return Plan(pictures, 'copy' if copy_audio and whole and not smart_first else
                'mix' if layers else 'none', identities, whole, smart_first, parts,
                retimes=retimes, edge_crf=edge_crf, fps=float(rate))


def mux_audio(ffmpeg, job, graph, video, output, cancelled, report, *, feeder=None):
    from .audio_export import compile_audio_mix
    from ..rendering.advanced_renderer import _run_streaming_process
    from .packet_audio import consecutive_audio
    with export_phase('audio_filter_plan'):
        native = consecutive_audio(ffmpeg, job, graph, cancelled)
        inputs, filters, label = native or compile_audio_mix(ffmpeg, job, graph['audio_mix'], audio_verified=True)
    note_export('packet_audio', dict(sequential=bool(native), count=len(graph['audio_mix'])))
    if not label:
        raise ValueError('工程音轨不可用')
    video_input = ['-i', str(video)] if feeder is None else [
        '-f', 'mp4', '-analyzeduration', '250000', '-probesize', '1048576', '-i', 'pipe:0']
    def build(layers):
        sound = (inputs, filters, label) if layers is graph['audio_mix'] else compile_audio_mix(
            ffmpeg, job, layers, audio_verified=True)
        cmd = [str(ffmpeg), '-hide_banner', '-nostdin', '-loglevel', 'error', '-xerror', '-y', *video_input,
               *sound[0], '-filter_complex_threads', '1', '-filter_complex', ';'.join(sound[1]),
               '-map', '0:v:0', '-map', sound[2], '-c:v', 'copy', '-c:a', 'aac',
               '-b:a', f'{job.settings.audio_bitrate_kbps}k', '-movie_timescale', '720000',
               '-progress', 'pipe:1', '-nostats', str(output)]
        if job.settings.audio_sample_rate:
            cmd[-1:-1] = ['-ar', str(job.settings.audio_sample_rate)]
        if job.settings.audio_channels:
            cmd[-1:-1] = ['-ac', str(job.settings.audio_channels)]
        return cmd
    report('正在拼接音视频 · 视频复制，音频连续混音 AAC')
    def line(text):
        if text.startswith('out_time_us=') and text[12:].strip().isdigit():
            report(f'正在混音封装 · {int(text[12:])/1e6:.1f} 秒')
    from .command_budget import fitted_command
    with fitted_command(ffmpeg, job, build, graph['audio_mix'], cancelled=cancelled, audio_verified=True) as cmd:
        code, log = _run_streaming_process(cmd, on_line=line, cancelled=cancelled, purpose='ffmpeg Studio packet mux', stdin_feeder=feeder)
    if code:
        from .export_failure import ffmpeg_failure
        raise ffmpeg_failure(code, log, encoder='copy', stage='mux', fps=job.settings.fps)
    if any(issue in str(log).lower() for issue in ('non-monoton', 'timestamp discontinuity', 'corrupt')):
        raise ValueError('交错封装时间戳或音频数据异常')


def inward_range(plan, job, cancelled):
    """Offer only bounded, in-clip adjustments to a single export range."""
    import av
    from .packet_merge import _check_nals
    from .smart_gop import _video
    if len(plan.requested or plan.parts) != 1:
        return None
    path, a, b = (plan.requested or plan.parts)[0]
    with av.open(str(path), timeout=4) as source:
        v, length, _ = _video(source, source.streams.video[0].average_rate)
        def edge(seconds, left):
            position = Fraction(str(seconds)) / v.time_base
            if not left and position == v.duration:
                return round(seconds*1000)
            source.seek(int(position), stream=v, backward=True)
            for i, packet in enumerate(source.demux(v)):
                if cancelled():
                    raise InterruptedError()
                if i > 4096 or not packet.size:
                    break
                if not packet.is_keyframe or not _check_nals(packet, length):
                    continue
                if left and packet.pts < position:
                    continue
                ms = packet.pts * v.time_base * 1000
                if ms.denominator == 1:
                    return int(ms)
                break
        first, last = edge(a, True), edge(b, False)
        if first is None or last is None or not round(a*1000) <= first < last <= round(b*1000):
            return None
        origin = round((job.start_seconds or 0)*1000) - round(a*1000)
        return (origin + first, origin + last, first-round(a*1000), last-round(b*1000))


def audio_plan(audio, graph):
    if audio == 'copy':
        return 'AUDIO_COPY'
    if audio == 'none':
        return 'AUDIO_NONE'
    layers = graph.get('audio_mix', ())
    end = -1
    for row in sorted(layers, key=lambda layer: layer['timeline_in_ms']):
        if row['timeline_in_ms'] < end:
            return 'AUDIO_STREAM_MIX'
        end = row['timeline_out_ms']
    return 'AUDIO_NATIVE_FILTER'


def inspect_plan(ffmpeg, job, graph, cancelled=lambda: False):
    result = _inspect_plan(ffmpeg, job, graph, cancelled)
    if result['strategy'] != 'FULL_RENDER':
        result['audio_plan'] = audio_plan(result['audio'], graph)
        result.setdefault('fps', job.settings.fps or graph.get('fps'))
        result.setdefault('temporary_video', False)
    return result


def _inspect_plan(ffmpeg, job, graph, cancelled):
    """Bounded local decision. No output, no scan of interior GOPs."""
    from .whole_remux import try_whole
    from .precise_gop import _render
    from .whole_concat import try_concat
    from .packet_merge import AudioUnsafe, check_audio
    from .precise_clock import reference_rate
    mode = job.export_context.get('delivery_mode')
    if not job.settings.fps and graph.get('fps') in (23.976, 29.97, 59.94):
        graph = dict(graph, fps=reference_rate(graph, job.media_path))
    if mode == 'full':
        return dict(strategy='FULL_RENDER')
    from .flv_remux import try_flv
    native = try_flv(ffmpeg, job, graph, None, cancelled, None, inspect_only=True)
    if not native:
        native = try_whole(ffmpeg, job, graph, None, cancelled, None, inspect_only=True)
    if not native:
        native = try_concat(ffmpeg, job, graph, None, cancelled, None, inspect_only=True)
    if native:
        native['temporary_video'] = bool(native.get('parts_count') and native['audio']=='mix')
        return native
    if job.export_context.get('preserve_audio_streams'):
        raise ValueError('保留独立音轨需要完整且未处理的源音轨')
    plan = analyze(ffmpeg, job, graph, cancelled)
    windows = _render(plan.parts, None, cancelled, None, inspect_only=True,
                      retimes=plan.retimes, edge_crf=plan.edge_crf)
    copied = sum(b-a for a,b,copy in windows if copy)
    encoded = sum(b-a for a,b,copy in windows if not copy)
    if (encoded or plan.smart_first) and mode == 'lossless':
        raise ValueError('需要处理剪切边界或传输参数')
    audio = plan.audio
    if audio == 'copy':
        try:
            check_audio(plan.parts, cancelled)
        except AudioUnsafe:
            audio = 'mix'
    return dict(fps=plan.fps,
                temporary_video=audio=='mix' and (plan.whole or mode=='lossless' or bool(job.export_context.get('staged_packets'))),
                strategy='SMART_RENDER' if encoded else 'VIDEO_COPY_AUDIO_ENCODE' if audio == 'mix'
                else 'CONCAT_STREAM_COPY' if plan.whole else 'KEYFRAME_STREAM_COPY',
                audio=audio, copied_packets=copied, encoded_frames=encoded, pending_packet_checks=True)


def execute(ffmpeg, job, graph, plan, staged, cancelled, report):
    from .packet_merge import merge, AudioUnsafe
    audio = plan.audio
    if audio == 'copy':
        try:
            stats = merge(plan.parts, staged, cancelled, report, audio=True)
            return stats, audio
        except AudioUnsafe as error:
            report(f'音频需连续编码 · {error}')
            audio = 'mix'
    if (audio == 'mix' and not plan.whole and job.export_context['delivery_mode'] != 'lossless'
            and not job.export_context.get('staged_packets')):
        from contextvars import copy_context
        from .precise_gop import _render
        import av
        from threading import Event
        stats = {}
        context = copy_context()
        closed = Event()
        def interrupted():
            return closed.is_set() or cancelled()

        def feed(pipe):
            stats['startup_to_pipe'] = perf_counter()-start
            stats.update(context.run(_render, plan.parts, None, interrupted, report, pipe=pipe,
                                     retimes=plan.retimes, edge_crf=plan.edge_crf))
            stats['_feed_done'] = perf_counter()

        feed.stop_requested = closed
        with export_phase('interleaved_export'):
            start = perf_counter()
            try:
                mux_audio(ffmpeg, job, graph, None, staged, cancelled, report, feeder=feed)
            finally:
                closed.set()
        if '_feed_done' not in stats:
            raise ValueError('视频包管道未完成')
        stats['drain_and_exit'] = perf_counter()-stats.pop('_feed_done')
        with av.open(str(staged), timeout=4) as result:
            if result.streams.video[0].codec_context.extradata.hex() != stats.pop('expected_avcc'):
                raise ValueError('交错封装后视频配置不一致')
        return dict(stats, temporary_video=False, streamed_video=True), audio
    from contextlib import nullcontext
    with (temporary_artifact(Path(job.output_path), 'partial') if audio == 'mix'
          else nullcontext(staged)) as video:
        try:
            if plan.smart_first:
                raise ValueError('源传输参数或末帧需要智能渲染')
            with export_phase('packet_copy_mux'):
                stats = merge(plan.parts, video, cancelled, report, audio=False)
        except ValueError:
            if job.export_context['delivery_mode'] == 'lossless' or (plan.whole and not plan.smart_first):
                raise
            from .precise_gop import render_video
            report('正在处理剪切边界')
            with export_phase('smart_video'):
                stats = render_video(plan.parts, video, cancelled, report,
                                     retimes=plan.retimes, edge_crf=plan.edge_crf)
        if audio == 'mix':
            with export_phase('continuous_audio_and_mux'):
                mux_audio(ffmpeg, job, graph, video, staged, cancelled, report)
        return stats, audio


def attempt(ffmpeg, job, graph, progress, cancelled, trace):
    started = perf_counter()
    result = _attempt(ffmpeg, job, graph, progress, cancelled, trace)
    if result is not None:
        job.completion_metadata['packet_job_seconds'] = perf_counter() - started
        job.completion_metadata['packet_cleanup_seconds'] = max(
            0., perf_counter() - job.completion_metadata.pop('_cleanup_start', perf_counter()))
    return result


def _attempt(ffmpeg, job, graph, progress, cancelled, trace):
    from .studio_render import export_progress, STAGE_ENCODE, STAGE_VALIDATE
    cancelled = cancelled or (lambda: False)
    job.export_context.pop('inward_range', None)
    job.export_context.pop('packet_fallback', None)
    job.export_context.pop('full_encode_reason', None)
    output = Path(job.output_path).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    def report(message):
        if cancelled():
            raise InterruptedError()
        if progress:
            progress(export_progress(STAGE_ENCODE, stage_label='智能导出', message=message,
                                     packet_title=message.split(' · ')[0]))
    def meter(seconds, speed, mb, index, total, elapsed):
        if progress:
            progress(export_progress(STAGE_ENCODE, stage_label='复制原始视频',
                packet_title='正在无损合并视频', out_time_us=round(seconds*1e6),
                percent=100*seconds/job.duration_seconds, speed=f'{speed:.2f}x',
                copied_size=f'{mb:.1f} MB', message=f'素材 {index}/{total} · {mb:.1f} MB · {mb/elapsed:.1f} MB/s'))
    report.meter = meter
    used = {c['asset_id'] for t in graph.get('video_tracks', ()) for c in t.get('clips', ())}
    sources = {Path(a['canonical_source']) for a in graph.get('media_pool', ())
               if a['asset_id'] in used and a.get('canonical_source')}
    if job.settings.audio_codec != 'none':
        sources.update(Path(row['source_path']) for row in graph.get('audio_mix', ()) if row.get('source_path'))
    # Native muxers may fail before they can return a plan. Do not let an
    # exception switch an in-flight job to another version of its source.
    frozen = {path: identity(path) for path in sources if path.is_file()}
    with temporary_artifact(output, 'partial') as staged:
        plan = None
        try:
            report('正在分析关键帧与音轨')
            from .whole_remux import try_whole
            from .flv_remux import try_flv
            with export_phase('whole_route'):
                native = try_flv(ffmpeg, job, graph, staged, cancelled, report)
                if not native:
                    native = try_whole(ffmpeg, job, graph, staged, cancelled, report)
            if not native:
                from .whole_concat import try_concat
                native = try_concat(ffmpeg, job, graph, staged, cancelled, report)
            if native:
                stats, audio, identities = native
                plan = Plan((), audio, identities, True)
            else:
                if job.export_context.get('preserve_audio_streams'):
                    raise ValueError('保留独立音轨需要完整且未处理的源音轨')
                with export_phase('packet_plan'):
                    plan = analyze(ffmpeg, job, graph, cancelled)
                stats, audio = execute(ffmpeg, job, graph, plan, staged, cancelled, report)
            copied, encoded, rate = stats['copied_packets'], stats['encoded_frames'], float(stats['fps'])
            strategy = ('SMART_RENDER' if encoded else 'VIDEO_COPY_AUDIO_ENCODE' if audio == 'mix'
                        else 'KEYFRAME_STREAM_COPY' if not plan.whole or stats.get('keyframe_trim') else
                        'DIRECT_REMUX' if stats.get('parts_count', len(plan.parts)) <= 1 else 'CONCAT_STREAM_COPY')
            receipt = dict(stats, fps=rate, strategy=strategy, audio=audio, copied_seconds=copied/rate,
                           encoded_seconds=encoded/rate, encoded_ratio=encoded/(copied+encoded))
            receipt['audio_plan'] = audio_plan(audio, graph)
            receipt.setdefault('temporary_video', audio == 'mix' and not stats.get('native_whole') and not stats.get('flv'))
            report(f'正在检查输出 · 复制 {copied} 包，重编码 {encoded} 帧')
            opts = dict(output_validation_options(job), expected_audio=audio != 'none')
            if stats.get('seam_frames') and opts['mode'] != 'full':
                opts['mode'] = 'smart'
                opts['cut_points'] += [i/rate for i in stats['seam_frames']]
            duration = stats.get('video_duration', (copied+encoded)/rate)
            with export_phase('packet_validation', level=opts['mode']):
                meta = validate_output(ffmpeg, staged, duration=duration, fps=rate,
                                       cancelled=cancelled, preview_path=job.completion_preview_path, **opts)
            video = next(s for s in meta['streams'] if s['codec_type'] == 'video')
            if video['codec_name'] != job.settings.codec:
                raise ValueError('输出编码与计划不符')
            if video.get('nb_frames') not in (None, 'N/A') and int(video['nb_frames']) != copied + encoded:
                raise ValueError('封装后的帧数与剪辑不一致')
            if sum(s['codec_type']=='audio' for s in meta['streams']) != stats.get('audio_count', int(audio != 'none')):
                raise ValueError('音轨数量不符')
            for stream in meta['streams']:
                kind = stream['codec_type']
                if kind not in ('audio', 'video'):
                    continue
                start = float(stream.get('start_time', 0))
                actual = float(stream.get('duration') or meta['format']['duration'])
                wanted = duration if kind == 'video' else job.duration_seconds
                if kind == 'video' and stats.get('flv'):
                    wanted += stats['video_start']
                if stream.get('duration'):
                    actual += start
                if (abs(actual-wanted) > .02051 or abs(start-stats.get(kind+'_start', 0)) > .0011):
                    raise ValueError('成片音视频起点或时长不一致')
        except InterruptedError:
            raise
        except Exception as exc:
            if cancelled():
                raise InterruptedError() from exc
            if any(identity(p) != stamp for p, stamp in frozen.items()):
                raise RuntimeError('导出期间素材改变，请重新导出') from exc
            reason = str(exc)[:240] or type(exc).__name__
            planned = isinstance(exc, FullEncodeRequired)
            note_export('full_encode_required' if planned else 'packet_fallback', dict(reason=reason))
            if job.export_context.get('preserve_audio_streams'):
                raise ValueError(f'无法独立保留音轨：{reason}') from exc
            from .export_failure import can_retry_render_route
            import errno
            if (not can_retry_render_route(exc) or isinstance(exc, (PermissionError, FileNotFoundError, TimeoutError))
                    or getattr(exc, 'errno', None) in (errno.EIO, errno.ENOSPC, errno.EROFS, errno.ENODEV)
                    or getattr(exc, 'winerror', None) in (21, 39, 112, 1117)):
                raise
            if job.export_context['delivery_mode'] == 'lossless':
                if plan and 'IDR' in reason:
                    try:
                        job.export_context['inward_range'] = inward_range(plan, job, cancelled)
                    except InterruptedError:
                        raise
                    except (ValueError, OSError, TypeError):
                        pass
                raise ValueError(f'无法无损复制视频：{reason}。可选智能渲染保持精确剪切、完整重新编码或返回修改。') from exc
            if planned:
                job.export_context['full_encode_reason'] = reason
                if progress:
                    progress(dict(encode_mode='full', notice=f'完整重新编码 · {reason}'))
            else:
                job.export_context['packet_fallback'] = reason
                if progress:
                    progress(dict(fallback='1', fallback_kind='packet', notice=f'改用完整重新编码：{reason}'))
            return None
        if any(identity(p) != stamp for p, stamp in {**plan.identities, **frozen}.items()):
            raise RuntimeError('导出期间素材改变，请重新导出')
        meta['packet_export'] = receipt
        note_export('packet_export', receipt)
        if trace:
            trace('packet_export', receipt)
        if progress:
            progress(export_progress(STAGE_VALIDATE, message='检查通过', percent=100))
        publish_output(staged, output, job, meta, cancelled=cancelled)
        job.completion_metadata['_cleanup_start'] = perf_counter()
        return output
