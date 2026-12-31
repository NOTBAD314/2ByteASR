"""Single, uncut source. Keep VFR packet timestamps and use one native mux."""
from dataclasses import replace
from fractions import Fraction
from math import isclose
from pathlib import Path
from time import monotonic

from .export_performance import export_phase
from .export_validation import _check_cancelled


def _duration(track):
    if track.get('duration'):
        return float(track['duration'])
    stamp = track.get('tags', {}).get('DURATION')
    if stamp:
        hours, minutes, seconds = stamp.split(':')
        return int(hours)*3600 + int(minutes)*60 + float(seconds)
    return None


def _audio(job, graph, parts, tracks):
    from .precise_export import same_audio
    from ..timeline.studio_track_gain import gain_amplitude
    settings = job.settings
    layers = graph['audio_mix']
    if job.export_context.get('preserve_audio_streams') and (not layers or settings.audio_codec != 'copy'):
        raise ValueError('当前工程没有可原样保留的独立音轨')
    if settings.audio_codec == 'none' or not layers:
        return 'none', ['-an'], []
    if settings.audio_codec not in ('copy', 'aac'):
        return None
    if len(layers) > 1 and not job.export_context.get('preserve_audio_streams'):
        return None  # Active layers are a Studio mix unless explicitly separated.
    selected, args = [], []
    for layer in layers:
        index = int(layer.get('stream_index', 0))
        if index < 0 or index >= len(tracks) or index in selected:
            return None
        track = tracks[index]
        if (track['codec_name'] != 'aac' or track.get('profile') != 'LC'
                or abs(float(track['start_time'])) > .001 or not track.get('extradata_size')):
            return None
        # Enforce a whole, unretimed, aligned lane even for gain-only conversion.
        unchanged = replace(job, settings=replace(settings, audio_codec='copy'))
        row = dict(layer, stream_index=0, gain_db=0, project_gain_db=0)
        if (not same_audio(unchanged, parts, [row]) or
                layer.get('source_out_ms', round(parts[0][2]*1000)) != round(parts[0][2]*1000)):
            return None
        selected.append(index)
        args += ['-map', f'0:a:{index}']
    # No envelopes or rate changes reach here. On independent, unmixed
    # tracks the two linear gains commute, including an exact cancellation.
    gains = [gain_amplitude(layer['gain_db']) * gain_amplitude(layer.get('project_gain_db', 0))
             for layer in layers]
    layouts = {1: 'mono', 2: 'stereo', 6: '5.1', 8: '7.1'}
    def matches(track):
        return (abs((_duration(track) or -1)-job.duration_seconds) <= .02051
                and (not settings.audio_sample_rate
                     or int(track.get('sample_rate') or 0) == settings.audio_sample_rate)
                and (not settings.audio_channels
                     or (track.get('channels') == settings.audio_channels
                         and track.get('channel_layout') == layouts.get(settings.audio_channels, 'unsupported'))))

    if (settings.audio_codec == 'copy' and all(isclose(g, 1., rel_tol=1e-14) for g in gains)
            and all(matches(tracks[i]) for i in selected)):
        return 'copy', args + ['-c:a', 'copy'], selected
    if len(selected) != 1:
        return None
    rate = settings.audio_sample_rate or 48000
    # Respect discontinuous packet clocks. In particular, OBS can leave a
    # gap when a device is reconnected. Never reset the clock before resampling.
    filters = [f'aresample={rate}:async=1:first_pts=0:min_hard_comp=0.001']
    if not isclose(gains[0], 1., rel_tol=1e-14):
        filters.append(f'volume={gains[0]:.15g}')
    filters += ['apad', f'atrim=duration={job.duration_seconds:.9f}']
    args += ['-af', ','.join(filters), '-c:a', 'aac', '-b:a', f'{settings.audio_bitrate_kbps}k']
    if settings.audio_channels:
        args += ['-ac', str(settings.audio_channels)]
    return 'mix', args, selected


def try_whole(ffmpeg, job, graph, staged, cancelled, report, *, inspect_only=False):
    from .precise_export import identity, picture_parts, probe_streams
    from ..rendering.advanced_renderer import _run_streaming_process
    _check_cancelled(cancelled)
    settings = job.settings
    if (settings.container not in ('mp4', 'mkv') or settings.codec not in ('h264', 'hevc')
            or job.ass_path or job.composition_resolved or job.preview_url):
        return None
    try:
        parts = picture_parts(job, graph, allow_whole=True)
    except ValueError:
        return None
    if len(parts) != 1:
        return None
    path, first, end = parts[0]
    if first or path.suffix.lower() not in ('.mp4', '.mkv') or abs(end-job.duration_seconds) > .00051:
        return None
    source = identity(path)
    streams, info, chapters = probe_streams(ffmpeg, path, cancelled)
    if (not streams or chapters or streams[0]['codec_type'] != 'video'
            or any(s['codec_type'] != 'audio' for s in streams[1:]) or abs(float(info['start_time'])) > .001):
        return None
    v = streams[0]
    duration = _duration(v) or float(info['duration'])
    start = float(v['start_time'])
    if (abs(duration-end) > .00051 or abs(float(info['duration'])-end) > .022
            or v['codec_name'] != settings.codec or not v.get('extradata_size')
            or v['pix_fmt'] != settings.pixel_format or v.get('side_data_list') or v.get('tags', {}).get('rotate')
            or v.get('sample_aspect_ratio', '1:1') not in ('1:1', 'N/A')
            or v.get('color_transfer') in ('smpte2084', 'arib-std-b67')
            or v.get('field_order', 'unknown') not in ('progressive', 'unknown')
            or (settings.width or graph['width'], settings.height or graph['height']) != (v['width'], v['height'])
            or not 0 <= start <= (.025 if path.suffix.lower() == '.mkv' else .001)):
        return None
    avg = float(Fraction(v['avg_frame_rate']))
    nominal = float(Fraction(v['r_frame_rate']))
    if settings.fps and (abs(avg-settings.fps) > 1e-6 or abs(nominal-settings.fps) > 1e-6):
        return None
    if graph.get('fps') and min(abs(graph['fps']-rate) for rate in (avg, nominal)) > .001:
        return None
    audio_plan = _audio(job, graph, parts, streams[1:])
    if audio_plan is None:
        return None
    audio, args, selected = audio_plan
    if start > .001 and not selected:
        return None
    if inspect_only:
        return dict(strategy='VIDEO_COPY_AUDIO_ENCODE' if audio == 'mix' else 'DIRECT_REMUX',
                    audio=audio, audio_streams=selected, encoded_frames=0)
    staged = Path(staged)
    if staged.is_symlink() or (staged.exists() and (staged.stat().st_nlink != 1 or staged.samefile(path))):
        raise ValueError('临时文件不能与源文件相同')
    command = [str(ffmpeg), '-nostdin', '-v', 'warning', '-xerror', '-y', '-i', str(path),
               '-map', '0:v:0', '-c:v', 'copy', *args, '-progress', 'pipe:1', '-nostats', str(staged)]
    report('正在无损合并视频 · 单素材重新封装' + ('，音频编码' if audio == 'mix' else ''))
    _check_cancelled(cancelled)
    begun = monotonic()
    current = {}

    def on_line(text):
        key, _, value = text.partition('=')
        if key in ('out_time_us', 'total_size') and value.isdigit():
            current[key] = int(value)
        if key == 'progress' and hasattr(report, 'meter'):
            elapsed = max(.001, monotonic()-begun)
            position = current.get('out_time_us', 0)/1e6
            report.meter(position, position/elapsed, current.get('total_size', 0)/1e6, 1, 1, elapsed)

    with export_phase('native_whole_mux', audio=audio):
        code, log = _run_streaming_process(command, cancelled=cancelled, on_line=on_line,
                                           purpose='Studio native whole-source remux')
    _check_cancelled(cancelled)
    if identity(path) != source:
        raise RuntimeError('重新封装期间素材已改变')
    # OBS hybrid MP4 track-name metadata can use raw udta. FFmpeg retries
    # that metadata atom successfully; this is not a packet decode failure.
    errors = [line for line in log.errors if not line.strip().endswith('] UDTA parsing failed retrying raw')]
    if code or errors or any(word in log.lower() for word in (
            'non-monoton', 'corrupt', 'truncated', 'premature', 'timestamp discontinuity')):
        raise ValueError('FFmpeg 无法保留素材时间戳或数据包')
    count = int(log.progress.get('frame', 0))
    if not count or (v.get('nb_frames') and int(v['nb_frames']) != count):
        raise ValueError('复制包数与源视频不一致')
    return (dict(fps=count/duration, copied_packets=count, encoded_frames=0, video_duration=duration,
                 codec=v['codec_name'], video_start=start, audio_start=0., audio_count=len(selected),
                 audio_streams=selected, native_whole=True), audio, {path: source})
