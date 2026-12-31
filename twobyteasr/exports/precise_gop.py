"""Exact external AVC cuts. The caller owns the staging file and audio plan."""
from bisect import bisect_left, bisect_right
from contextlib import ExitStack
from fractions import Fraction
from pathlib import Path
from time import perf_counter

from .export_validation import _check_cancelled
from .export_performance import export_phase
from .packet_merge import _frame, checked_picture
from .avc_timing import encoder_config, strip_transport, transport_free
from .smart_gop import GopUnavailable, _video


def _initial_qp(config):
    """Read one AVC PPS as an x264 header hint. _matches still checks every byte."""
    from .avc_timing import _rbsp
    if not config or config[:1] != b'\x01' or config[4:6] != b'\xff\xe1':
        return None
    start = 8 + int.from_bytes(config[6:8], 'big')
    length = int.from_bytes(config[start+1:start+3], 'big')
    pps = config[start+3:start+3+length]
    if config[start:start+1] != b'\x01' or pps[:1] != b'\x68' or not 2 <= len(pps) == length <= 256:
        return None
    bits = ''.join(f'{x:08b}' for x in _rbsp(pps[1:]))
    pos = 0

    def ue():
        nonlocal pos
        zeros = bits.index('1', pos) - pos
        first = pos + zeros
        pos = first + zeros + 1
        if zeros > 7 or pos > len(bits):
            raise ValueError
        return int(bits[first:pos], 2) - 1

    try:
        if ue() or ue():  # PPS and SPS identifiers
            return None
        pos += 2
        if ue():  # multiple slice groups
            return None
        ue()
        ue()
        pos += 3
        code = ue()  # signed pic_init_qp_minus26
        qp = 26 + ((code+1)//2 if code % 2 else -(code//2))
        return qp if 1 <= qp <= 51 else None
    except ValueError:
        return None


def _edge_encoder(video, rate, preset, crf=None):
    import av

    codec = video.codec_context
    nv = preset == 'nvenc'
    encoder = av.CodecContext.create('h264_nvenc' if nv else 'libx264', 'w')
    encoder.width, encoder.height = codec.width, codec.height
    encoder.pix_fmt = 'yuv420p'
    encoder.time_base, encoder.framerate = 1 / rate, rate
    encoder.sample_aspect_ratio = Fraction(1)
    encoder.flags |= av.codec.context.Flags.global_header
    encoder.thread_count = 4
    encoder.color_range = codec.color_range
    encoder.colorspace = codec.colorspace
    encoder.color_primaries = codec.color_primaries
    encoder.color_trc = codec.color_trc
    name, _, tuning = preset.partition(':')
    encoder.options = {'preset': name, 'x264-params': 'annexb=0' + (':' + tuning if tuning else '')}
    if crf is not None and not nv:
        # x264 also writes its initial CRF to the PPS. Initialize that
        # header from the source, then apply the requested CRF to every
        # encoded frame from frame zero. Never patch copied slice headers.
        qp = _initial_qp(codec.extradata)
        encoder.options['crf'] = str(qp or crf)
        if qp is not None and qp != crf:
            encoder.options['x264-params'] += f':zones=0,2147483646,crf={crf}'
    if nv:
        encoder.options = dict(preset='p5', rc='vbr', cq='17', b='0', profile='high', bf='3',
                               b_ref_mode='middle', maxrate='16000000', bufsize='20000000')
        if codec.extradata[1] == 77:
            encoder.options = dict(encoder.options, profile='main', bf='2', b_ref_mode='disabled')
    if not codec.has_b_frames:
        encoder.max_b_frames = 0
    encoder.open()
    return encoder


def _matches(encoder, video):
    original = video.codec_context.extradata
    if encoder.name == 'h264_nvenc':
        return transport_free(original) == transport_free(encoder_config(encoder))
    generated = encoder.extradata
    # The MP4 muxer strips x264's four trailing extension bytes on
    # Constrained Baseline. No SPS extensions are present (last byte 0).
    return original == generated or (
        original[1] == 66 and generated == original + bytes.fromhex('fcfaf900')
    )


def _matching_preset(video, rate, crf=None):
    # Never switch parameter sets in an avc1 sample entry. Comparing avcC
    # includes the NAL length, profile, level, SPS, PPS and VUI timing.
    presets = ['medium', 'veryfast', 'fast', 'ultrafast', 'slow', 'superfast']
    if crf is not None:
        # Some common High-profile recordings signal a single reference
        # and a neutral chroma offset. Keep medium's analysis for the
        # retimed GOP instead of inheriting the recorder's veryfast search.
        # x264's psy setting offsets chroma by -2. Require an exact match.
        presets.insert(1, 'medium:ref=1:chroma-qp-offset=2:b-adapt=2:subme=8')
    for preset in presets:
        if _matches(_edge_encoder(video, rate, preset, crf), video):
            return preset
    raise GopUnavailable('局部编码与原片的 H.264 SPS/PPS 不一致')


def _ranges(bounds, lo, hi):
    if not 0 <= lo < hi <= bounds[-1]:
        raise GopUnavailable('剪切区间超出视频范围')
    first = bounds[bisect_left(bounds, lo)]
    last = bounds[bisect_right(bounds, hi) - 1]
    if first >= last:
        yield lo, hi, False
        return
    if first > lo:
        yield lo, first, False
    yield first, last, True
    if last < hi:
        yield last, hi, False


def _edge(source, video, rate, step, lo, hi, preset, cancelled, times, warp=None, crf=None):
    t = perf_counter()
    encoder = _edge_encoder(video, rate, preset, crf)
    times['encoder_init'] += perf_counter() - t
    if not _matches(encoder, video):
        raise GopUnavailable('编码参数发生变化')
    cursor = lo
    written = 0
    count = warp.count if warp else hi - lo
    wanted = lo
    video.codec_context.thread_count = 4
    video.codec_context.thread_type = 'FRAME'
    t = perf_counter()
    for frame in source.decode(video):
        times['decode'] += perf_counter() - t
        t = perf_counter()
        _check_cancelled(cancelled)
        if frame.pts is None or frame.is_corrupt or frame.interlaced_frame:
            raise GopUnavailable('无法可靠解码剪切边界')
        if frame.pts < lo * step:
            continue
        if frame.pts != cursor * step:
            raise GopUnavailable('剪切边界缺帧')
        # A 2x clip skips samples, a .5x clip repeats them. Frame selection
        # is in presentation order, independent of B-frame decode order.
        while written < count and cursor == wanted:
            frame.pts, frame.time_base = written, 1 / rate
            frame.pict_type = 0
            t = perf_counter()
            packets = encoder.encode(frame)
            times['encode'] += perf_counter() - t
            yield from packets
            t = perf_counter()
            written += 1
            wanted = lo + (warp.sample(written) if warp else written)
        cursor += 1
        if cursor == hi:
            break
    if not warp and cursor == video.frames and hi == cursor + 1:
        # Like the compositor's tpad, hold the last picture for the rounded end.
        frame.pts = written
        t = perf_counter()
        packets = encoder.encode(frame)
        times['encode'] += perf_counter() - t
        yield from packets
        written += 1
        cursor += 1
    if cursor != hi or written != count:
        raise GopUnavailable('剪切边界提前结束')
    t = perf_counter()
    packets = encoder.encode(None)
    times['encode'] += perf_counter() - t
    yield from packets


def _packets(path, rate, lo, hi, copy, preset, cancelled, normalize, times, warp=None, crf=None):
    import av

    t = perf_counter()
    with av.open(str(path), timeout=4) as source:
        video, _, step = _video(source, rate)
        if lo:
            source.seek(min(lo, video.frames-1) * step, stream=video, backward=True)
        times['open_seek'] += perf_counter() - t
        if copy:
            t = perf_counter()
            previous = None
            for i, packet in enumerate(source.demux(video)):
                times['packet_read'] += perf_counter() - t
                if i % 128 == 0:
                    _check_cancelled(cancelled)
                if not packet.size:
                    continue
                if packet.is_corrupt or packet.pts % step or not lo <= packet.pts // step < hi:
                    raise GopUnavailable('复制包跨越剪切点')
                if (packet.duration != step or packet.dts is None
                        or (previous is not None and packet.dts != previous + step)):
                    raise GopUnavailable('复制区间解码时钟不连续')
                previous = packet.dts
                pts = packet.pts // step - lo
                if normalize:
                    packet = strip_transport(packet, video.codec_context.extradata)
                elif packet.is_keyframe:
                    _, packet = checked_picture(packet, 4, video.codec_context.extradata)
                yield packet, pts
                t = perf_counter()
                if i + 1 == hi - lo:
                    return
        else:
            for packet in _edge(source, video, rate, step, lo, hi, preset, cancelled, times, warp, crf):
                pts = packet.pts
                if normalize:
                    packet = strip_transport(packet, video.codec_context.extradata, annex=True)
                yield packet, pts


def _scheduled_packets(stack, windows, rate, preset, cancelled, normalize, times, crf=None):
    """Prepare at most two small closed edges ahead of the muxer.

    Only compressed access units cross the worker boundary. No retained
    decoder or NVENC context and no pending work outlives the export.
    """
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from collections import deque
    stop = Event()

    def interrupted():
        return stop.is_set() or bool(cancelled and cancelled())

    def read(window):
        path, lo, hi, copy, warp = window
        return _packets(path, rate, lo, hi, copy, preset, interrupted, normalize, times, warp, crf)

    def collect(window):
        size = 0
        packets = []
        for pair in read(window):
            size += pair[0].size
            if size > 24 * 1024 * 1024:
                return None  # redo this edge in streaming mode
            packets.append(pair)
        return packets

    pending = deque()
    edges = iter((i, w) for i, w in enumerate(windows)
                 if not w[3] and w[2]-w[1] <= 512 and (not w[4] or w[4].count <= 512))
    pool = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix='studio-cut'))
    stack.callback(stop.set)

    def advance():
        item = next(edges, None)
        if item is not None:
            pending.append((item[0], pool.submit(collect, item[1])))
    advance()
    advance()
    for i, window in enumerate(windows):
        _check_cancelled(cancelled)
        if pending and pending[0][0] == i:
            packets = pending.popleft()[1].result()
            advance()
            yield window, packets if packets is not None else read(window)
        else:
            yield window, read(window)


def _check_access_unit(packet, first):
    # avc1 with four-byte lengths. Reject in-band reconfiguration and
    # recovery-point I frames, even when marked as random access by MP4.
    if packet.is_discard or packet.is_corrupt or packet.has_sidedata('new_extradata') or (first and not packet.is_keyframe):
        raise GopUnavailable('数据包损坏或解码配置变化')
    data = memoryview(packet)
    offset = 0
    picture = False
    while offset + 4 < len(data):
        length = int.from_bytes(data[offset:offset + 4], 'big')
        kind = data[offset + 4] & 31
        if not length or data[offset + 4] & 128 or kind not in (1, 5, 6, 9, 12):
            raise GopUnavailable('视频包包含不支持的 NAL 或参数变化')
        if kind in (1, 5):
            if first and kind != 5:
                raise GopUnavailable('剪切边界并非 IDR')
            picture = True
        offset += 4 + length
    if not picture or offset != len(data):
        raise GopUnavailable('无效 AVC 数据包')


def _local_bounds(path, source, video, step, lo, hi, cancelled):
    """Seek directly to the two affected GOPs. Validate the interior at copy time."""
    from .precise_cache import cached
    if not 0 <= lo < hi <= video.frames:
        raise GopUnavailable('剪切区间超出视频范围')

    def around(frame):
        def load():
            source.seek(frame * step, stream=video, backward=True)
            earlier = None
            for i, packet in enumerate(source.demux(video)):
                if not i % 64:
                    _check_cancelled(cancelled)
                if i > 4096:
                    raise GopUnavailable('GOP 超出局部探测上限')
                if not packet.size or not packet.is_keyframe:
                    continue
                idr, _ = checked_picture(packet, 4, video.codec_context.extradata)
                if not idr:
                    raise GopUnavailable('关键帧不是 IDR')
                if packet.pts is None or packet.pts % step:
                    raise GopUnavailable('IDR 时间不在帧网格')
                n = packet.pts // step
                if n > frame:
                    break
                earlier = n
            else:
                n = video.frames
            if earlier is None or n - earlier > 4096:
                raise GopUnavailable('无法找到闭合 IDR 边界')
            return [earlier, n]

        key = f'gop-v1:{video.index}:{step}:{video.frames}:{frame}'
        with export_phase('local_idr_lookup'):
            previous, following = cached(path, key, load, cancelled)
        if not 0 <= previous <= frame < following <= video.frames:
            raise GopUnavailable('局部索引无效')
        return previous, following

    bounds = {0, video.frames}
    if lo:
        bounds.update(around(lo))
    if hi < video.frames:
        bounds.update(around(hi))
    return sorted(bounds)


def _render(parts, target, cancelled, progress, *, inspect_only=False, pipe=None,
            retimes=None, edge_crf=None):
    import av

    _check_cancelled(cancelled)
    target = Path(target) if not inspect_only and pipe is None else None
    if target is not None and (target.is_symlink() or (target.exists() and (
        target.stat().st_nlink != 1 or any(target.samefile(path) for path, _, _ in parts)
    ))):
        raise GopUnavailable('临时文件与源素材相同')
    progress = progress or (lambda message: None)
    progress('正在分析关键帧')
    with ExitStack() as stack:
        indexes = {}
        windows = []
        elapsed = Fraction(0)
        total = 0
        normalize = False
        for index, (path, start, end) in enumerate(parts):
            _check_cancelled(cancelled)
            if path not in indexes:
                source = stack.enter_context(av.open(str(path), timeout=4))
                if not indexes:
                    rate = source.streams.video[0].average_rate
                    template, _, ticks = _video(source, rate)
                video, length, step = _video(source, rate)
                codec = video.codec_context
                if (length != 4 or codec.format.name != 'yuv420p' or codec.codec_tag != 'avc1'
                        or not codec.extradata):
                    raise GopUnavailable('需要配置相同的 AVC1 8 位视频')
                if codec.extradata != template.codec_context.extradata:
                    if transport_free(codec.extradata) != transport_free(template.codec_context.extradata):
                        raise GopUnavailable('AVC 参数集不一致')
                    normalize = True
                packet = next(source.demux(video))
                if packet.dts not in (0, -step, -2 * step, -3 * step) or packet.pts != 0:
                    raise GopUnavailable('起始解码时间异常')
                delay = -packet.dts // step
                if not indexes:
                    reorder = delay
                if reorder != delay:
                    raise GopUnavailable('解码延迟不一致')
                indexes[path] = source, video, step
            first, stop = _frame(start, rate), _frame(end, rate)
            total += stop - first
            elapsed += Fraction(str(end)) - Fraction(str(start))
            if _frame(elapsed, rate) != total:
                raise GopUnavailable('累计时间偏离工程帧边界')
            limit = indexes[path][1].frames
            warp = retimes.get(index) if retimes else None
            if warp:
                if not 0 <= first < stop <= limit or first + warp.sample(warp.count-1) != stop - 1:
                    raise GopUnavailable('变速区间超出视频范围')
                windows.append((path, first, stop, False, warp))
                continue
            pad = stop == limit + 1 and start < float(limit / rate) and index == len(parts)-1
            if pad:
                bounds = _local_bounds(path, *indexes[path], first, limit-1, cancelled) if first < limit-1 else [0, limit]
                last = max(b for b in bounds if b < limit)
                if first < last:
                    windows.extend((path, *r, None) for r in _ranges(bounds, first, last))
                windows.append((path, max(first, last), stop, False, None))
                continue
            bounds = _local_bounds(path, *indexes[path], first, stop, cancelled)
            for lo, hi, copy in _ranges(bounds, first, stop):
                windows.append((path, lo, hi, copy, None))
        if not any(window[3] for window in windows):
            raise GopUnavailable('没有可直接复制的完整 GOP')
        needs_encoder = not all(w[3] for w in windows)
        if (reorder == 3 or template.codec_context.extradata[1] == 77) and needs_encoder:
            normalize = True
        preset = ('nvenc' if normalize else _matching_preset(template, rate, edge_crf)) if needs_encoder else None
        # A few isolated 1x frames lack the surrounding pictures that a
        # continuous encode can use for prediction. Protect tiny cut-only
        # jobs without changing CRF, presets, retimes or copied pictures.
        if (needs_encoder and not normalize and not retimes and edge_crf
                and all(copy or (hi-lo)*4 <= rate for _, lo, hi, copy, _ in windows)):
            guarded = f'{preset}:qpmax={edge_crf}'
            if _matches(_edge_encoder(template, rate, guarded, edge_crf), template):
                preset = guarded
        if normalize:
            config = transport_free(template.codec_context.extradata)
        if inspect_only:
            if needs_encoder:
                if not _matches(_edge_encoder(template, rate, preset, edge_crf), template):
                    raise GopUnavailable('局部编码参数不匹配')
            return [(lo, lo + warp.count if warp else hi, copy) for _, lo, hi, copy, warp in windows]
        template_config = template.codec_context.extradata
        seams, retimed = [], []
        copied = encoded = 0
        times = dict.fromkeys(('encoder_init', 'decode', 'encode', 'open_seek', 'packet_read', 'mux_write'), 0.)
        options = {'movie_timescale': '720000'}
        if pipe is not None:
            # Closed fragments travel down a blocking OS pipe. No index is
            # retained for seeking; the final MP4 is written by FFmpeg.
            options.update(movflags='empty_moov+default_base_moof+frag_keyframe+skip_trailer',
                           frag_duration='500000', frag_size='4194304')
        with av.open(pipe if pipe is not None else str(target), 'w', format='mp4', options=options) as dest:
            result = dest.add_stream_from_template(template)
            result.time_base = template.time_base
            if normalize:
                result.codec_context.extradata = config
            scheduled = _scheduled_packets(stack, windows, rate, preset, cancelled, normalize, times, edge_crf)
            for (path, lo, hi, copy, warp), packets in scheduled:
                progress('正在复制原始视频' if copy else '正在处理变速区间' if warp else '正在处理剪切边界')
                base = copied + encoded
                size = warp.count if warp else hi - lo
                if warp:
                    retimed.append((base, base + size, float(warp.speed)))
                seams.append(base)
                count = 0
                expected, pending = 0, set()
                with export_phase('copy_mux' if copy else 'edge_encode_mux', frames=size):
                    for packet, pts in packets:
                        _check_access_unit(packet, count == 0)
                        # Keep the original decode lead, including on 1-frame
                        # edges where x264 would otherwise emit DTS == PTS.
                        if not 0 <= pts < size or pts < count - reorder:
                            raise GopUnavailable('重排时间戳无效')
                        if pts < expected or pts in pending:
                            raise GopUnavailable('重复的画面时间')
                        pending.add(pts)
                        while expected in pending:
                            pending.remove(expected)
                            expected += 1
                        if len(pending) > 64:
                            raise GopUnavailable('显示时钟不连续')
                        packet.stream = result
                        packet.time_base = template.time_base
                        packet.pts = (base + pts) * ticks
                        packet.dts = (base + count - reorder) * ticks
                        packet.duration = ticks
                        t = perf_counter()
                        dest.mux(packet)
                        times['mux_write'] += perf_counter() - t
                        count += 1
                if count != size:
                    raise GopUnavailable('视频帧数不匹配')
                if copy:
                    copied += count
                else:
                    encoded += count
        if normalize and pipe is None:
            with av.open(str(target), timeout=4) as check:
                if check.streams.video[0].codec_context.extradata != config:
                    raise GopUnavailable('封装后参数集与已验证配置不一致')
    stats = dict(copied_packets=copied, encoded_frames=encoded, fps=float(rate), seam_frames=seams,
                 edge_encoder=preset.partition(':')[0] if preset else None,
                 transport_normalized=normalize, video_seconds=times)
    if retimed:
        stats['retimed_ranges'] = retimed
    if encoded and edge_crf is not None:
        stats['edge_crf'] = edge_crf if preset != 'nvenc' else None
        if ':' in preset:
            stats['edge_x264_params'] = preset.partition(':')[2]
    if pipe is not None:
        stats['expected_avcc'] = (config if normalize else template_config).hex()
    return stats


def render_video(parts, target, cancelled, progress, *, retimes=None, edge_crf=None):
    """Write a silent staged MP4 or signal fallback. Never publish from here."""
    try:
        return _render(parts, target, cancelled, progress, retimes=retimes, edge_crf=edge_crf)
    except (InterruptedError, GopUnavailable):
        raise
    except Exception as exc:
        raise GopUnavailable('H.264 局部渲染失败：' + type(exc).__name__) from exc
