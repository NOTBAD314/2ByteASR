"""Join complete CFR AVC tracks from Matroska on an exact MP4 clock."""
from contextlib import nullcontext
from fractions import Fraction
from pathlib import Path
from time import monotonic

from .export_performance import export_phase
from .export_scratch import temporary_artifact
from .export_validation import _check_cancelled
from .packet_merge import _check_nals
from .whole_remux import _duration


def _parameters(job, graph, streams, info, chapters, end):
    video = streams[0]
    settings = job.settings
    if (chapters or 'matroska' not in info['format_name'] or float(info['start_time'])
            or video['codec_type'] != 'video' or video['codec_name'] != 'h264'
            or video.get('field_order') != 'progressive' or float(video['start_time'])
            or any(s['codec_type'] != 'audio' for s in streams[1:])
            or not video.get('extradata_hash') or video.get('side_data_list')
            or video.get('tags', {}).get('rotate') or video['pix_fmt'] != 'yuv420p'
            or video.get('sample_aspect_ratio', '1:1') not in ('1:1', 'N/A')
            or video.get('color_transfer') in ('smpte2084', 'arib-std-b67')
            or (video['width'], video['height']) != (settings.width or graph['width'], settings.height or graph['height'])
            or abs((_duration(video) or float(info['duration'])) - end) > .00051):
        raise ValueError('MKV 画面或时长不适合完整拼接')
    rate = Fraction(video['avg_frame_rate'])
    count = Fraction(str(end))*rate
    delay = int(video['has_b_frames'])
    if (not 0 < rate <= 120 or rate != Fraction(video['r_frame_rate'])
            or abs((settings.fps or graph.get('fps') or float(rate))-float(rate)) > 1e-6
            or count.denominator != 1 or delay not in (0, 1, 2, 3)):
        raise ValueError('MKV 时长不能准确对应工程帧数')
    signature = tuple(video.get(k) for k in (
        'extradata_hash width height profile level color_space color_range color_transfer '
        'color_primaries chroma_location').split())
    return (signature, rate, delay), int(count)


def _packets(src, video, config, rate, delay, expected, cancelled):
    """Only regenerate timestamps that agree with every original millisecond."""
    if (video.time_base != Fraction(1, 1000) or video.codec_context.extradata != config
            or not config or config[0] != 1 or len(config) < 7 or config[4] & 3 != 3):
        raise ValueError('MKV 编码参数不同')
    # Test |timestamp - frame / rate| <= 1/2 millisecond with integers.
    num, denom = rate.numerator, 1000*rate.denominator
    pending = set()
    index = next_frame = 0
    for packet in src.demux(video):
        if not index % 64:
            _check_cancelled(cancelled)
        if not packet.size:
            continue
        if (packet.pts is None or packet.is_corrupt or packet.is_discard
                or packet.has_sidedata('new_extradata')
                or not packet.duration or abs(packet.duration*num-denom) >= num):
            raise ValueError('MKV 包损坏或时间不完整')
        frame = (packet.pts*num+denom//2)//denom
        dts = index-delay
        if (not next_frame <= frame < expected or frame < dts or frame in pending
                or abs(packet.pts*num-frame*denom)*2 > num
                or (packet.dts is None and dts >= 0)
                or (packet.dts is not None and abs(packet.dts*num-dts*denom)*2 > num)):
            raise ValueError('MKV 的显示或解码时钟不连续')
        idr = _check_nals(packet, 4, config)
        if index == 0 and (frame != 0 or not idr):
            raise ValueError('MKV 起点缺少独立 IDR')
        pending.add(frame)
        while next_frame in pending:
            pending.remove(next_frame)
            next_frame += 1
        if len(pending) > 64:
            raise ValueError('MKV 画面重排超出限制')
        yield packet, frame, dts
        index += 1
    if index != expected or next_frame != expected:
        raise ValueError('MKV 末尾帧数不完整')


def try_concat(ffmpeg, job, graph, staged, cancelled, report, *, inspect_only=False):
    from .precise_export import identity, picture_parts, probe_streams, mux_audio
    import av
    if (job.settings.container != 'mp4' or job.settings.codec != 'h264' or job.settings.pixel_format != 'yuv420p'
            or job.export_context.get('preserve_audio_streams') or job.preview_url or job.composition_resolved):
        return None
    _check_cancelled(cancelled)
    try:
        parts = picture_parts(job, graph)
        if len(parts) < 2 or any(start or p.suffix.lower() != '.mkv' for p, start, _ in parts):
            return None
        layers = graph['audio_mix'] if job.settings.audio_codec != 'none' else []
        paths = {p for p, _, _ in parts} | {Path(layer['source_path']).resolve() for layer in layers}
        identities = {p: identity(p) for p in paths}
        if not inspect_only:
            staged = Path(staged)
            if staged.is_symlink() or (staged.exists() and (staged.stat().st_nlink != 1 or any(
                    staged.samefile(p) for p in paths))):
                return None
        header = config = None
        inputs = {}
        counts, seams = [], []
        total = 0
        for path, _, end in parts:
            _check_cancelled(cancelled)
            if path not in inputs:
                inputs[path] = probe_streams(ffmpeg, path, cancelled)
            current, count = _parameters(job, graph, *inputs[path], end)
            if header is not None and current != header:
                return None
            header = current
            _, rate, delay = header
            with av.open(str(path), timeout=4) as src:
                v = src.streams.video[0]
                config = config or v.codec_context.extradata
                next(_packets(src, v, config, rate, delay, count, cancelled))
            if total:
                seams.append(total)
            total += count
            counts.append(count)
        if abs(float(total/rate)-job.duration_seconds) > .00051:
            return None
        audio = 'mix' if layers else 'none'
        stats = dict(fps=float(rate), copied_packets=total, encoded_frames=0, parts_count=len(parts),
                     seam_frames=seams, video_duration=float(total/rate), codec='h264')
        if inspect_only:
            return dict(stats, strategy='VIDEO_COPY_AUDIO_ENCODE' if layers else 'CONCAT_STREAM_COPY',
                        audio=audio, pending_packet_checks=True)
        with (temporary_artifact(staged, 'partial') if layers else nullcontext(staged)) as target:
            started = last = monotonic()
            base = size = 0
            with export_phase('mkv_copy_mux'), av.open(str(target), 'w', format='mp4') as dest:
                for i, ((path, _, _), count) in enumerate(zip(parts, counts)):
                    _check_cancelled(cancelled)
                    report(f'正在无损合并视频 · MKV {i+1}/{len(parts)}')
                    with av.open(str(path), timeout=4) as src:
                        video = src.streams.video[0]
                        if not base:
                            output = dest.add_stream_from_template(video)
                            output.time_base = 1/rate
                        for packet, pts, dts in _packets(src, video, config, rate, delay, count, cancelled):
                            packet.stream = output
                            packet.time_base = 1/rate
                            packet.pts, packet.dts, packet.duration = base+pts, base+dts, 1
                            size += packet.size
                            dest.mux(packet)
                            if not pts % 64 and hasattr(report, 'meter') and monotonic()-last > .4:
                                last = monotonic()
                                position = float((base+dts+delay)/rate)
                                report.meter(position, position/(last-started), size/1e6, i+1, len(parts), last-started)
                        base += count
            if layers:
                with export_phase('continuous_audio_and_mux'):
                    mux_audio(ffmpeg, job, graph, target, staged, cancelled, report)
        _check_cancelled(cancelled)
        return stats, audio, identities
    except InterruptedError:
        raise
    except (ValueError, KeyError, StopIteration, IndexError, TypeError, ZeroDivisionError):
        return None
