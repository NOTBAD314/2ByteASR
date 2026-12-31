"""Checked remux into a private staging MP4. Caller validates output before publication."""

from fractions import Fraction
from pathlib import Path
from time import monotonic

from .export_validation import _check_cancelled
from .smart_gop import _video


class AudioUnsafe(ValueError):
    """Use the continuous sample-domain mix instead of joining AAC packets."""


def _audio_header(src, duration, first):
    if len(src.streams.audio) != 1:
        raise AudioUnsafe("需要单条 AAC 音轨")
    stream = src.streams.audio[0]
    ctx = stream.codec_context
    if (ctx.name != "aac" or ctx.profile != "LC" or not ctx.extradata
            or stream.start_time != 0 or stream.time_base != Fraction(1, ctx.sample_rate)
            or not stream.duration or stream.duration * stream.time_base != duration
            or (not first and stream.duration % 1024)):
        raise AudioUnsafe("AAC 时长、格式或采样边界不匹配")
    return stream, (ctx.extradata, ctx.sample_rate, ctx.layout.name)


def _check_nals(packet, length, config=None, *, repeated=None):
    """Reject changed in-band AVC configuration and malformed length prefixes."""
    data = memoryview(packet)
    offset = 0
    picture = None
    while offset < len(data):
        size = int.from_bytes(data[offset:offset + length], "big")
        offset += length
        if not size or offset + size > len(data) or data[offset] & 128:
            raise ValueError("AVC 数据包损坏")
        kind = data[offset] & 31
        if kind in (1, 5):
            if picture is not None and kind != picture:
                raise ValueError("同一视频包中混合不同切片类型")
            picture = kind
        elif kind in (7, 8) and config is not None and config[5] == 225:
            if repeated is not None:
                repeated.append((offset-length, offset+size))
            # OBS repeats the unchanged parameter sets at random access.
            end = 8 + int.from_bytes(config[6:8], 'big')
            pos = 6 if kind == 7 else end + 1
            if (config[end] != 1 or int.from_bytes(config[pos:pos+2], 'big') != size
                    or data[offset:offset+size] != config[pos+2:pos+2+size]):
                raise ValueError("带内 AVC 参数变化")
        elif kind not in (6, 9, 12):
            raise ValueError("额外 AVC 参数集或不支持的 NAL")
        offset += size
    if picture is None:
        raise ValueError("视频包缺少画面")
    return picture == 5 and packet.is_keyframe


def checked_picture(packet, length, config):
    import av
    if packet.is_discard or packet.is_corrupt or packet.has_sidedata('new_extradata'):
        raise ValueError('视频包损坏或更改了参数集')
    repeats = []
    idr = _check_nals(packet, length, config, repeated=repeats)
    if repeats:
        # avc1 already carries these exact SPS/PPS in its sample entry.
        data = bytearray(packet)
        for left, right in reversed(repeats):
            del data[left:right]
        original = packet
        packet = av.Packet(data)
        packet.pts, packet.dts = original.pts, original.dts
        packet.time_base = original.time_base
        packet.duration = original.duration
        packet.is_keyframe = original.is_keyframe
    return idr, packet


def _frame(seconds, rate):
    exact = Fraction(str(seconds))
    number = round(exact * rate)
    if abs(number / rate - exact) > Fraction(1, 2000):
        raise ValueError("时间不在源帧边界")
    return number


def check_audio(parts, cancelled):
    import av
    signature = None
    for index, (path, start, end) in enumerate(parts):
        _check_cancelled(cancelled)
        with av.open(str(path), timeout=5) as src:
            v = src.streams.video[0]
            if start or not v.duration or _frame(end, v.average_rate) != v.frames:
                raise AudioUnsafe("剪切音频需要连续混音")
            track, config = _audio_header(src, v.duration * v.time_base, index == 0)
            if index and (signature != config or next(src.demux(track)).pts != 0):
                raise AudioUnsafe("AAC 有编码延迟或音频参数不同")
            signature = config
    return signature


def merge(parts, target, cancelled, progress, *, audio=False):
    """Copy only complete IDR intervals. Compare both clocks before each mux.

    The caller owns target, an exclusive scratch file (truncated in place), and checks visual metadata.
    The output may be incomplete on any exception and must then be discarded.
    """
    import av

    _check_cancelled(cancelled)
    if not parts:
        raise ValueError("需要有效素材")
    target = Path(target)
    if target.exists() and (target.is_symlink() or target.stat().st_nlink != 1
                            or any(target.samefile(part[0]) for part in parts)):
        raise ValueError("不能覆盖输入素材或链接")
    if audio:
        signature = check_audio(parts, cancelled)

    count = samples = total_bytes = 0
    elapsed = Fraction(0)
    rate = last_dts = None
    begun = updated = monotonic()
    with av.open(str(target), "w", format="mp4", options={"movie_timescale": "720000"}) as out:
        for index, (path, start, end) in enumerate(parts):
            _check_cancelled(cancelled)
            with av.open(str(path), timeout=5) as src:
                rate = rate or src.streams.video[0].average_rate
                if not rate:
                    raise ValueError("没有可靠帧率")
                video, length, step = _video(src, rate)
                first, stop = _frame(start, rate), _frame(end, rate)
                if not 0 <= first < stop <= video.frames:
                    raise ValueError("片段超出素材范围")
                elapsed += Fraction(str(end)) - Fraction(str(start))
                if _frame(elapsed, rate) != count + stop - first:
                    raise ValueError("累计时间偏离工程帧边界")
                if index == 0:
                    config = video.codec_context.extradata
                    dest = out.add_stream_from_template(video)
                    dest.time_base = video.time_base
                elif config != video.codec_context.extradata:
                    raise ValueError("AVC 参数集不同")
                streams = [video]
                if audio:
                    track, current = _audio_header(src, video.duration * video.time_base, index == 0)
                    if current != signature:
                        raise AudioUnsafe("音轨配置已变化")
                    streams.append(track)
                    if not index:
                        sound = out.add_stream_from_template(track)
                        sound.time_base = track.time_base
                    cursor = None
                # Probe a late cut before spending minutes copying a long prefix.
                # The streaming pass still verifies every retained timestamp.
                if stop < video.frames:
                    src.seek(stop * step, stream=video, backward=True)
                    edge = next(src.demux(video))
                    if edge.pts != stop * step or not _check_nals(edge, length, config):
                        raise ValueError("剪切终点不是安全 IDR 帧")
                if first or stop < video.frames:
                    src.seek(first * step, stream=video, backward=True)

                if progress:
                    progress(f"正在无损合并视频 · 素材 {index + 1}/{len(parts)}")
                shift = (count - first) * step
                started = closed = False
                pending = set()
                expected = first
                for serial, packet in enumerate(src.demux(*streams)):
                    if serial % 64 == 0:
                        _check_cancelled(cancelled)
                        now = monotonic()
                        if progress and now - updated >= 0.4:
                            updated = now
                            mb = total_bytes / 1e6
                            speed = float(count / rate) / (now - begun)
                            if hasattr(progress, 'meter'):
                                progress.meter(float(count / rate), speed, mb, index + 1, len(parts), now - begun)
                            else:
                                progress(f"复制 {index + 1}/{len(parts)} · {mb:.1f} MB · "
                                     f"{mb/(now-begun):.1f} MB/s · {speed:.1f}×")
                    if not packet.size:
                        continue
                    if packet.is_corrupt or packet.has_sidedata("new_extradata"):
                        raise ValueError("数据包损坏或解码配置变化")
                    if packet.stream.type == "audio":
                        if cursor is None:
                            cursor = packet.pts
                            if cursor != 0 and (index or cursor != -1024 or not packet.has_sidedata("skip_samples")):
                                raise AudioUnsafe("非零音频起点")
                        if (packet.pts != cursor or packet.dts != cursor or not packet.duration
                                or not 0 < packet.duration <= 1024
                                or (packet.duration != 1024 and (index + 1 < len(parts)
                                    or cursor + packet.duration != track.duration))
                                or (cursor >= 0 and packet.has_sidedata("skip_samples"))):
                            raise AudioUnsafe("AAC 采样时间不连续或含填充")
                        cursor += packet.duration
                        packet.pts += samples
                        packet.dts += samples
                        packet.stream = sound
                    else:
                        if (packet.pts is None or packet.dts is None or packet.pts % step
                                or packet.duration != step or packet.is_discard):
                            raise ValueError("视频时间戳不连续或为可变帧率")
                        frame = packet.pts // step
                        idr, packet = checked_picture(packet, length, config)
                        if not started:
                            if frame < first and first:
                                continue
                            if frame != first or not idr:
                                raise ValueError("剪切起点不是安全 IDR 帧")
                            started = True
                        if frame == stop and idr and stop < video.frames:
                            closed = True
                            break
                        if frame >= stop or frame < expected or frame in pending:
                            raise ValueError("剪切终点不是安全 IDR 或显示顺序跨界")
                        pending.add(frame)
                        while expected in pending:
                            pending.remove(expected)
                            expected += 1
                        if len(pending) > 64:
                            raise ValueError("显示时间不连续")
                        packet.pts += shift
                        packet.dts += shift
                        clock = packet.dts * video.time_base
                        if last_dts is not None and clock - last_dts != 1 / rate:
                            raise ValueError("解码时间不连续")
                        last_dts = clock
                        packet.stream = dest
                        count += 1
                    total_bytes += packet.size
                    out.mux(packet)
                if expected != stop or (stop < video.frames and not closed):
                    raise ValueError("视频不完整或终点不是安全 IDR")
                if audio:
                    if cursor != track.duration:
                        raise AudioUnsafe("音轨数据不完整")
                    samples += cursor
    _check_cancelled(cancelled)
    if progress:
        seconds = max(1e-6, monotonic() - begun)
        progress(f"复制完成 · {total_bytes / 1e6:.1f} MB · "
                 f"{total_bytes / 1e6 / seconds:.1f} MB/s · {float(count / rate) / seconds:.1f}×")
    return dict(copied_packets=count, encoded_frames=0, fps=float(rate), copied_bytes=total_bytes)
