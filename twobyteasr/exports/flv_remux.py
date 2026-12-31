"""Verified FLV AVC access units. Preserve the relative presentation origin.

A recorder can restart its clock without an IDR. Demux through each requested
stop, including the prefix, and require both clocks to prove continuous before
publishing. No speculative seek, compressed silence, or generated video PTS.
"""
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from time import monotonic

from .export_validation import _check_cancelled
from .packet_merge import _check_nals
from .export_performance import export_phase


def _require(ok, reason):
    if not ok:
        raise ValueError('FLV：' + reason)


def _header(mux, graph, settings):
    _require(mux.format.name == 'flv' and len(mux.streams.video) == 1 and
             len(mux.streams.audio) == 1 and len(mux.streams) == 2, '需要单视频和单音轨')
    video, audio = mux.streams.video[0], mux.streams.audio[0]
    vc, ac = video.codec_context, audio.codec_context
    rate = video.average_rate
    _require(vc.name == 'h264' and vc.extradata and vc.extradata[0] == 1 and vc.extradata[4] & 3 == 3
             and vc.pix_fmt == 'yuv420p' and (video.sample_aspect_ratio or 1) == 1
             and vc.color_trc not in (16, 18) and rate and 15 <= rate <= 120 and rate == video.base_rate,
             '仅支持普通恒帧率 8 位 AVC')
    _require((vc.width, vc.height) == (settings.width or graph['width'], settings.height or graph['height'])
             and abs(float(rate)-(settings.fps or graph.get('fps') or float(rate))) < 1e-6, '需转换画面尺寸或帧率')
    _require(ac.name == 'aac' and ac.profile == 'LC' and ac.extradata and ac.sample_rate in (44100, 48000)
             and ac.layout.name in ('mono', 'stereo'), '音频格式或采样率不支持')
    _require(audio.time_base == video.time_base == Fraction(1, 1000) and audio.start_time is not None
             and video.start_time is not None and mux.start_time == audio.start_time*1000
             and 0 <= video.start_time-audio.start_time <= 250, '起点或时钟无法确认')
    return (rate, vc.extradata, vc.color_range, vc.colorspace, vc.color_trc, vc.color_primaries), audio.start_time, video.start_time


def _tail(path, origin, rate):
    """Corroborate a putative EOF with the last FLV tag chain, including CTS."""
    last = None
    with path.open('rb') as stream:
        end = stream.seek(0, 2)
        for _ in range(96):
            if end <= 13:
                break
            stream.seek(end-4)
            size = int.from_bytes(stream.read(4), 'big')
            end -= size+4
            _require(size >= 11 and end >= 13, '尾部标签截断')
            stream.seek(end)
            tag = stream.read(16)
            _require(len(tag) >= 11 and int.from_bytes(tag[1:4], 'big')+11 == size
                     and tag[8:11] == bytes(3), '尾部标签长度不一致')
            if tag[0] == 9 and size >= 16 and tag[12] == 1:
                dts = (tag[7] << 24) + int.from_bytes(tag[4:7], 'big')
                pts = dts+int.from_bytes(tag[13:16], 'big', signed=True)
                last = pts if last is None else max(last, pts)
        _require(last is not None, '无法确认尾部视频范围')
        return last-origin+1000/float(rate)


def _audio_mode(job, graph, parts):
    from .precise_export import same_audio
    layers = sorted(graph['audio_mix'], key=lambda row: row['timeline_in_ms'])
    if job.settings.audio_codec == 'none' or not layers:
        _require(not job.export_context.get('preserve_audio_streams'), '没有可保留的音轨')
        return 'none', []
    plain = replace(job, settings=replace(job.settings, audio_codec='copy'))
    _require(same_audio(plain, parts, [dict(row, gain_db=0, project_gain_db=0) for row in layers]),
             '叠加、变速或偏移音轨需使用工程混音')
    if (len(parts) == 1 and not parts[0][1] and same_audio(job, parts, layers)
            and not job.settings.audio_channels and not job.settings.audio_sample_rate):
        return 'copy', layers
    _require(not job.export_context.get('preserve_audio_streams'), '无法独立保留原音轨')
    return 'mix', layers


def _packets(mux, signature, origin, first, start, stop, cancelled):
    """Require monotone DTS, complete presentation coverage and a stable AAC clock."""
    video, audio = mux.streams.video[0], mux.streams.audio[0]
    rate, config = signature[:2]
    num, den = rate.numerator, rate.denominator*1000
    hz = audio.codec_context.sample_rate
    audio_config = audio.codec_context.extradata
    # A validated FLV clock is quantized to milliseconds, not a new rate.
    pictures = samples = expected = 0
    pending = set()
    begun = closed = False
    initial_dts = None
    for serial, packet in enumerate(mux.demux()):
        if not serial % 128:
            _check_cancelled(cancelled)
        if not packet.size:
            continue
        _require(packet.pts is not None and packet.dts is not None and not packet.is_corrupt
                 and not packet.is_discard and not packet.has_sidedata('new_extradata')
                 and not packet.has_sidedata('skip_samples')
                 and video.codec_context.extradata == config and audio.codec_context.extradata == audio_config,
                 '数据损坏、编码配置切换或包含采样填充')
        stamp = packet.pts-origin
        if packet.stream.index == audio.index:
            _require(packet.pts == packet.dts and abs(stamp*hz-samples*1000) <= hz,
                     '音频时钟跳变或中途断流')
            if samples*1000 < stop*hz and (samples+2048)*1000 > start*hz:
                yield False, samples, packet
            samples += 1024
        elif not closed:
            if initial_dts is None:
                initial_dts = packet.dts
            _require(abs((packet.dts-initial_dts)*num-pictures*den) <= num and
                     packet.dts <= packet.pts, '视频解码时钟不连续')
            frame = ((packet.pts-first)*num+den//2)//den
            _require(abs((packet.pts-first)*num-frame*den) <= num and expected <= frame
                     and frame not in pending and frame <= expected+64, '显示时间跳变或帧重复')
            repeated = []
            idr = _check_nals(packet, 4, config, repeated=repeated)
            if repeated:
                import av
                raw = bytearray(packet)
                for left, right in reversed(repeated):
                    del raw[left:right]
                original = packet
                packet = av.Packet(raw)
                packet.pts, packet.dts = original.pts, original.dts
                packet.time_base, packet.duration = original.time_base, original.duration
                packet.is_keyframe = original.is_keyframe
            _require(pictures or (idr and frame == 0), '首帧不是独立 IDR')
            if idr:
                _require(not pending and frame == expected, '开放 GOP 跨越关键帧')
            if stamp >= stop:
                _require(stamp == stop and idr, '结束点不是安全 IDR，或声明时长短于尾部画面')
                closed = True
            else:
                pending.add(frame)
                while expected in pending:
                    pending.remove(expected)
                    expected += 1
                if stamp >= start:
                    if not begun:
                        _require(idr and (not start or stamp == start), '开始点不是独立 IDR')
                        begun = True
                    yield True, stamp, packet
                else:
                    _require(not begun, '起始 GOP 跨越剪口')
                pictures += 1
        if closed and samples*1000 >= stop*hz:
            break
        _require(abs(samples*1000//hz - (first-origin+pictures*den//num)) < 1500,
                 '音视频交错超出安全窗口')
    _require(begun and not pending and (closed or abs((first-origin-stop)*num+pictures*den) <= num),
             '文件截断或尾部显示时刻不符')
    _require(samples*1000 >= (stop-1)*hz, '尾部音频缺失')


def _filter(audio, layer):
    import av
    from ..timeline.studio_track_gain import gain_amplitude
    gain = gain_amplitude(layer['gain_db'])*gain_amplitude(layer.get('project_gain_db', 0))
    if gain == 1:
        return None
    ac = audio.codec_context
    g = av.filter.Graph()
    source = g.add_abuffer(sample_rate=ac.sample_rate, format='fltp', layout=ac.layout.name,
                           time_base=Fraction(1, ac.sample_rate))
    g.link_nodes(source, g.add('volume', f'volume={gain:.12f}'), g.add('abuffersink'))
    g.configure()
    return g


def _write(parts, output, options, job, graph, signature, mode, layers, cancelled, report):
    import av
    base = count = audio_cursor = size = 0
    video_out = audio_out = None
    last_dts = None
    started = last = monotonic()
    with av.open(str(output), 'w', **options) as out:
        for index, (path, a, b) in enumerate(parts):
            start, stop = round(a*1000), round(b*1000)
            report(f'正在复制 FLV 视频 · 素材 {index+1}/{len(parts)}')
            with av.open(str(path), timeout=5) as mux:
                current, origin, first = _header(mux, graph, job.settings)
                _require(signature == current, '编码配置改变')
                video, audio = mux.streams.video[0], mux.streams.audio[0]
                ac = audio.codec_context
                hz = ac.sample_rate
                if video_out is None:
                    video_out = out.add_stream_from_template(video)
                    video_out.time_base = video.time_base
                    if mode == 'copy':
                        audio_out = out.add_stream_from_template(audio)
                        audio_out.time_base = Fraction(1, hz)
                    elif mode == 'mix':
                        audio_out = out.add_stream('aac', rate=hz)
                        audio_out.layout = ac.layout.name
                        audio_out.bit_rate = job.settings.audio_bitrate_kbps*1000
                processor = _filter(audio, layers[index]) if mode == 'mix' else None
                first_sample = round(Fraction(start*hz, 1000))
                end_sample = first_sample + round(Fraction((base+stop-start)*hz, 1000))-audio_cursor
                for picture, pos, packet in _packets(mux, signature, origin, first, start, stop, cancelled):
                    if picture:
                        packet.pts += base-start-origin
                        packet.dts += base-start-origin
                        _require(last_dts is None or 0 < packet.dts-last_dts <= 1000/float(signature[0])+1,
                                 '剪口解码时间不连续')
                        last_dts = packet.dts
                        packet.stream = video_out
                        size += packet.size
                        out.mux(packet)
                        count += 1
                        if not count % 64 and hasattr(report, 'meter') and monotonic()-last > .4:
                            last = monotonic()
                            elapsed = last-started
                            seconds = (base+pos-start)/1000
                            report.meter(seconds, seconds/elapsed, size/1e6, index+1, len(parts), elapsed)
                    elif mode == 'copy':
                        if pos >= round(job.duration_seconds*hz/1024)*1024:
                            continue
                        packet.pts = packet.dts = pos
                        packet.time_base = Fraction(1, hz)
                        packet.duration = 1024
                        packet.stream = audio_out
                        out.mux(packet)
                        audio_cursor += 1024
                    elif mode == 'mix':
                        frames = packet.decode()
                        _require(len(frames) == 1 and frames[0].samples == 1024, 'AAC 帧不完整')
                        frame = frames[0]
                        lo, hi = max(0, first_sample-pos), min(1024, end_sample-pos)
                        if hi <= lo:
                            continue
                        if lo or hi != 1024:
                            frame = av.AudioFrame.from_ndarray(frame.to_ndarray()[:, lo:hi].copy(),
                                                               format='fltp', layout=ac.layout.name)
                            frame.sample_rate = hz
                        frame.time_base = Fraction(1, hz)
                        frame.pts = audio_cursor
                        if processor:
                            processor.push(frame)
                            frame = processor.pull()
                        for compressed in audio_out.encode(frame):
                            out.mux(compressed)
                        audio_cursor += hi-lo
                base += stop-start
                if mode == 'copy':
                    _require(audio_cursor == round(job.duration_seconds*hz/1024)*1024,
                             '复制音频包数不一致')
                if mode == 'mix':
                    _require(audio_cursor == round(Fraction(base*hz, 1000)), '剪口采样数不一致')
        if mode == 'mix':
            for packet in audio_out.encode(None):
                out.mux(packet)
    return count


def try_flv(ffmpeg, job, graph, staged, cancelled, report, *, inspect_only=False):
    import av
    from .precise_export import identity, picture_parts, probe_streams
    paths = {a['asset_id']: Path(a['canonical_source']) for a in graph.get('media_pool', [])}
    if not any(p.suffix.lower() == '.flv' for p in paths.values()):
        return None
    settings = job.settings
    _require(settings.container in ('mp4', 'mkv') and settings.codec == 'h264'
             and settings.pixel_format == 'yuv420p' and not job.composition_resolved,
             '输出要求画面转换')
    parts = picture_parts(job, graph, allow_whole=True)
    if not any(p.suffix.lower() == '.flv' for p, _, _ in parts):
        return None
    _require(all(p.suffix.lower() == '.flv' for p, _, _ in parts), '混合容器')
    mode, layers = _audio_mode(job, graph, parts)
    identities = {p: identity(p) for p, _, _ in parts}
    signature = sound = lead = None
    trimmed = False
    for path, a, b in parts:
        _check_cancelled(cancelled)
        streams, info, chapters = probe_streams(ffmpeg, path, cancelled)
        meta = next(s for s in streams if s['codec_type'] == 'video')
        _require(not chapters and not meta.get('side_data_list') and not meta.get('tags', {}).get('rotate')
                 and meta.get('field_order') == 'progressive', '非逐行、旋转或有章节')
        with av.open(str(path), timeout=5) as src:
            current, origin, first = _header(src, graph, settings)
            if signature is None:
                signature = current
                lead = 0 if a else first-origin
            else:
                _require(a or first == origin, '接入片头带视频延迟，需补画面')
            _require(current == signature, '视频参数集、颜色或帧率不同')
            track = src.streams.audio[0].codec_context
            if mode != 'none':
                sound = sound or (track.sample_rate, track.layout.name)
                _require(sound == (track.sample_rate, track.layout.name)
                         and settings.audio_sample_rate in (0, track.sample_rate)
                         and settings.audio_channels in (0, track.channels), '需重采样或声道转换')
            end_ms = _tail(path, origin, current[0])
            delta = end_ms-round(b*1000)
            _require(delta >= -1, '请求超出实际末帧')
            if 1 < delta < 250 and abs(float(info.get('duration') or 0)-b) <= .001:
                raise ValueError('FLV：容器声明时长早于最后显示帧，不能直接丢弃尾部参考帧')
            if a or delta > 1:
                trimmed = True
    _require(not lead or mode != 'none', '移除音轨会丢失原容器首帧延迟')
    if mode == 'copy':
        samples = round(job.duration_seconds*sound[0])
        if abs(samples-round(samples/1024)*1024) > sound[0]/1000:
            _require(not job.export_context.get('preserve_audio_streams'), 'AAC 末端未落在采样包边界')
            mode = 'mix'
    _require(not (mode == 'mix' and settings.container == 'mkv'), 'MKV 音频编码预卷无法证明')

    route = ('VIDEO_COPY_AUDIO_ENCODE' if mode == 'mix' else 'KEYFRAME_STREAM_COPY' if trimmed
             else 'CONCAT_STREAM_COPY' if len(parts)>1 else 'DIRECT_REMUX')
    if inspect_only:
        return dict(strategy=route, audio=mode, pending_packet_checks=True, encoded_frames=0)
    staged = Path(staged)
    _require(not staged.is_symlink() and (not staged.exists() or
             (staged.stat().st_nlink == 1 and not any(staged.samefile(p) for p in identities))),
             '目标是原片或链接')
    options = (dict(format='mp4', options={'movie_timescale': '720000'}) if settings.container == 'mp4'
               else dict(format='matroska', options={'avoid_negative_ts': 'disabled'}))
    with export_phase('flv_packet_mux'):
        count = _write(parts, staged, options, job, graph, signature, mode, layers, cancelled, report)
    _check_cancelled(cancelled)
    duration = job.duration_seconds - lead/1000
    return (dict(copied_packets=count, encoded_frames=0, fps=count/duration, video_start=lead/1000,
                 video_duration=duration, codec='h264', keyframe_trim=trimmed, parts_count=len(parts),
                 flv=True), mode, identities)
